// bind_liquid.cpp — LiquidSolver'ın Python bağlaması.
//
// Diziler (nz, ny, nx) sırasındadır (x en hızlı); yüzey dizileri kendi
// yönünde bir uzundur: fmx (nz, ny, nx+1), fmy (nz, ny+1, nx), fmz (nz+1, ny, nx).
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <memory>
#include <string>

#include "fpe.hpp"
#include "plic.hpp"
#include "registry.hpp"
#include "solver.hpp"

HRMA_FENV_ACCESS_FILE

namespace {

namespace py = pybind11;
using namespace hrma::native::liquid;
using Arr = py::array_t<double, py::array::c_style | py::array::forcecast>;

const char* const kHistoryFields[kHistoryColumns] = {
    "t", "dt", "liquid_volume", "mass", "cg_x", "cg_y", "cg_z",
    "force_x", "force_y", "force_z", "moment_x", "moment_y", "moment_z",
    "momentum_x", "momentum_y", "momentum_z", "kinetic_energy", "speed_max",
    "divergence_dt", "poisson_iterations", "liquid_out", "gas_out",
    "liquid_out_rate", "gas_out_rate", "g_x", "g_y", "g_z"};

std::array<int, 3> shape_for(const Layout& l, int d) {
    std::array<int, 3> s = l.n;
    if (d >= 0) s[static_cast<std::size_t>(d)] += 1;
    return s;
}

void load(const Layout& l, const Arr& a, int d, Field<double>& f, const char* name) {
    const auto s = shape_for(l, d);
    if (a.ndim() != 3 || a.shape(0) != s[2] || a.shape(1) != s[1] || a.shape(2) != s[0])
        throw std::invalid_argument(std::string(name) + " dizisinin boyutu ızgarayla uyuşmuyor");
    auto r = a.unchecked<3>();
    for (int k = 0; k < s[2]; ++k)
        for (int j = 0; j < s[1]; ++j)
            for (int i = 0; i < s[0]; ++i) f[l.id(i, j, k)] = r(k, j, i);
}

Arr dump(const Layout& l, const Field<double>& f, int d) {
    const auto s = shape_for(l, d);
    Arr a({s[2], s[1], s[0]});
    auto w = a.mutable_unchecked<3>();
    for (int k = 0; k < s[2]; ++k)
        for (int j = 0; j < s[1]; ++j)
            for (int i = 0; i < s[0]; ++i) w(k, j, i) = f[l.id(i, j, k)];
    return a;
}

double get(const py::dict& d, const char* k) {
    if (!d.contains(k)) throw std::invalid_argument(std::string("eksik alan: ") + k);
    return d[k].cast<double>();
}

void only(const py::dict& d, std::initializer_list<const char*> allowed, const char* what) {
    for (auto item : d) {
        const std::string key = item.first.cast<std::string>();
        bool ok = false;
        for (const char* a : allowed) ok = ok || key == a;
        if (!ok) throw std::invalid_argument(std::string(what) + ": tanınmayan alan '" + key + "'");
    }
}

std::unique_ptr<LiquidSolver> make(const std::array<double, 3>& spacing, const Arr& cm,
                                   const std::vector<Arr>& fm, const Arr& c0,
                                   const py::dict& fluids, const Arr& accel,
                                   const py::list& openings, const py::dict& controls,
                                   const std::string& geometry, double depth) {
    auto s = std::make_unique<LiquidSolver>();
    if (cm.ndim() != 3) throw std::invalid_argument("cm üç boyutlu olmalı (nz, ny, nx)");
    for (double h : spacing)
        if (!(h > 0.0)) throw std::invalid_argument("ızgara aralığı pozitif olmalı");
    const int nz = static_cast<int>(cm.shape(0));
    const int ny = static_cast<int>(cm.shape(1));
    const int nx = static_cast<int>(cm.shape(2));
    if (nx < 4 || ny < 4 || (nz != 1 && nz < 4))
        throw std::invalid_argument("her yönde en az 4 hücre gerekir (2B'de nz = 1)");
    s->lay.build(nx, ny, nz, spacing);
    if (geometry == "axisymmetric") {
        if (nz != 1) throw std::invalid_argument("eksenel simetride nz = 1 olmalı");
        s->axisymmetric = true;
    } else if (geometry != "cartesian") {
        throw std::invalid_argument("geometry 'cartesian' ya da 'axisymmetric' olmalı");
    }
    if (!(depth > 0.0)) throw std::invalid_argument("derinlik çarpanı pozitif olmalı");
    s->depth = depth;
    const std::size_t sz = s->lay.size;
    s->c.assign(sz, 0.0);
    s->cm.assign(sz, 0.0);
    s->p.assign(sz, 0.0);
    for (int d = 0; d < 3; ++d) {
        s->u[static_cast<std::size_t>(d)].assign(sz, 0.0);
        s->fm[static_cast<std::size_t>(d)].assign(sz, 0.0);
    }
    load(s->lay, cm, -1, s->cm, "cm");
    load(s->lay, c0, -1, s->c, "c0");
    if (static_cast<int>(fm.size()) != s->lay.dim)
        throw std::invalid_argument("fm listesi yön sayısı kadar dizi içermeli");
    for (int d = 0; d < s->lay.dim; ++d)
        load(s->lay, fm[static_cast<std::size_t>(d)], d, s->fm[static_cast<std::size_t>(d)], "fm");
    only(fluids, {"rho_l", "rho_g", "mu_l", "mu_g", "sigma"}, "fluids");
    s->fl = Fluids{get(fluids, "rho_l"), get(fluids, "rho_g"), get(fluids, "mu_l"),
                   get(fluids, "mu_g"), get(fluids, "sigma")};
    only(controls, {"cfl", "dt_max", "div_tol", "max_iter", "no_slip"}, "controls");
    if (controls.contains("cfl")) s->ctl.cfl = get(controls, "cfl");
    if (controls.contains("dt_max")) s->ctl.dt_max = get(controls, "dt_max");
    if (controls.contains("div_tol")) s->ctl.div_tol = get(controls, "div_tol");
    if (controls.contains("max_iter")) s->ctl.max_iter = controls["max_iter"].cast<int>();
    if (controls.contains("no_slip")) s->ctl.no_slip = controls["no_slip"].cast<bool>();
    if (accel.ndim() != 2 || accel.shape(1) != 4 || accel.shape(0) < 1)
        throw std::invalid_argument("accel (n, 4) olmalı: t, gx, gy, gz");
    auto a = accel.unchecked<2>();
    for (py::ssize_t i = 0; i < accel.shape(0); ++i) {
        for (py::ssize_t q = 0; q < 4; ++q)
            if (!std::isfinite(a(i, q))) throw std::invalid_argument("accel sonlu değil");
        if (i > 0 && !(a(i, 0) > a(i - 1, 0)))
            throw std::invalid_argument("accel zamanı artan olmalı");
        s->gt.push_back(a(i, 0));
        s->gx.push_back(a(i, 1));
        s->gy.push_back(a(i, 2));
        s->gz.push_back(a(i, 3));
    }
    for (auto item : openings) {
        const py::dict o = item.cast<py::dict>();
        only(o, {"dir", "side", "kind", "mask", "times", "values", "c_in"}, "opening");
        Opening w;
        w.dir = o["dir"].cast<int>();
        w.side = o["side"].cast<int>();
        const std::string kind = o["kind"].cast<std::string>();
        if (kind != "flow" && kind != "pressure")
            throw std::invalid_argument("açıklık türü 'flow' ya da 'pressure' olmalı");
        w.kind = kind == "flow" ? 0 : 1;
        w.times = o["times"].cast<std::vector<double>>();
        w.values = o["values"].cast<std::vector<double>>();
        if (w.times.empty() || w.times.size() != w.values.size())
            throw std::invalid_argument("açıklık zaman/değer tablosu boş ya da uyumsuz");
        if (o.contains("c_in")) w.c_in = o["c_in"].cast<double>();
        if (w.dir < 0 || w.dir >= s->lay.dim || (w.side != 0 && w.side != 1))
            throw std::invalid_argument("açıklık yönü/yanı geçersiz");
        // mask: yüzey düzleminde (dir'e dik iki eksen, dizi sırası z,y,x) bool.
        const Arr m = o["mask"].cast<Arr>();
        std::array<int, 3> n = s->lay.n;
        const std::size_t dd = static_cast<std::size_t>(w.dir);
        const int fixed = w.side == 0 ? 0 : n[dd];
        n[dd] = 1;
        if (m.ndim() != 3 || m.shape(0) != n[2] || m.shape(1) != n[1] || m.shape(2) != n[0])
            throw std::invalid_argument("açıklık maskesinin boyutu yanlış");
        auto mm = m.unchecked<3>();
        for (int k = 0; k < n[2]; ++k)
            for (int j = 0; j < n[1]; ++j)
                for (int i = 0; i < n[0]; ++i) {
                    if (mm(k, j, i) == 0.0) continue;
                    int ix[3] = {i, j, k};
                    ix[w.dir] = fixed;
                    const std::size_t id = s->lay.id(ix[0], ix[1], ix[2]);
                    if (s->fm[dd][id] > 0.0) {
                        w.faces.push_back(id);
                        w.area += s->fm[dd][id];
                    }
                }
        if (w.faces.empty()) throw std::invalid_argument("açıklık hiçbir açık yüzeye düşmüyor");
        s->openings.push_back(w);
    }
    s->initialise();
    return s;
}

py::dict history(const LiquidSolver& s) {
    const py::ssize_t n = static_cast<py::ssize_t>(s.history.size()) / kHistoryColumns;
    py::dict d;
    for (int q = 0; q < kHistoryColumns; ++q) {
        py::array_t<double> a(n);
        auto w = a.mutable_unchecked<1>();
        for (py::ssize_t i = 0; i < n; ++i)
            w(i) = s.history[static_cast<std::size_t>(i * kHistoryColumns + q)];
        d[kHistoryFields[q]] = a;
    }
    return d;
}

void bind_liquid(py::module_& m) {
    py::register_exception<SolverFailure>(m, "SolverFailure", PyExc_RuntimeError);
    m.def("plane_volume", &plane_volume, "Birim küpte n·x <= alpha hacmi");
    m.def("plane_alpha", &plane_alpha, "plane_volume'un tersi");
    m.def("slab_volume", &slab_volume, "Yüzeye bitişik dilimdeki sıvı hacmi");
    py::class_<LiquidSolver>(m, "LiquidSolver")
        .def(py::init(&make), py::arg("spacing"), py::arg("cm"), py::arg("fm"),
             py::arg("c0"), py::arg("fluids"), py::arg("accel"),
             py::arg("openings") = py::list(), py::arg("controls") = py::dict(),
             py::arg("geometry") = "cartesian", py::arg("depth") = 1.0)
        .def("advance", &LiquidSolver::advance, py::arg("t_end"),
             py::arg("max_steps") = 1000000L, py::call_guard<py::gil_scoped_release>())
        .def("set_velocity",
             [](LiquidSolver& s, int d, const Arr& a) {
                 if (d < 0 || d >= s.lay.dim) throw std::invalid_argument("yön geçersiz");
                 load(s.lay, a, d, s.u[static_cast<std::size_t>(d)], "hız");
                 for (std::size_t q = 0; q < s.lay.size; ++q)
                     if (!(s.fm[static_cast<std::size_t>(d)][q] > 0.0))
                         s.u[static_cast<std::size_t>(d)][q] = 0.0;
             })
        .def("velocity",
             [](const LiquidSolver& s, int d) {
                 if (d < 0 || d >= s.lay.dim) throw std::invalid_argument("yön geçersiz");
                 return dump(s.lay, s.u[static_cast<std::size_t>(d)], d);
             })
        .def_property_readonly("c", [](const LiquidSolver& s) { return dump(s.lay, s.c, -1); })
        .def_property_readonly("p", [](const LiquidSolver& s) { return dump(s.lay, s.p, -1); })
        .def_property_readonly("curvature",
                               [](const LiquidSolver& s) { return dump(s.lay, s.curvature(), -1); })
        .def_property_readonly("t", [](const LiquidSolver& s) { return s.t; })
        .def_property_readonly("steps", [](const LiquidSolver& s) { return s.steps; })
        .def_property_readonly("clip_total", [](const LiquidSolver& s) { return s.clip_total; })
        .def_property_readonly("curvature_fallback",
                               [](const LiquidSolver& s) { return s.curvature_fallback; })
        .def_property_readonly("openings_out",
                               [](const LiquidSolver& s) {
                                   py::list l;
                                   for (const auto& o : s.openings)
                                       l.append(py::make_tuple(o.liquid_out, o.gas_out));
                                   return l;
                               })
        .def("liquid_volume", &LiquidSolver::liquid_volume)
        .def("fluid_volume", &LiquidSolver::fluid_volume)
        .def("history", &history);
}

}  // namespace

REGISTER_BINDINGS(bind_liquid)
