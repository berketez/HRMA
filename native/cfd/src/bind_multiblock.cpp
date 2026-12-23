// bind_multiblock.cpp — hrma_cfd_native.multiblock alt modülü (COKBLOK).
//
// Çekirdek mb_topology / mb_grid / mb_exchange / ambient_bc başlıklarındadır;
// burada yalnız Python sınırı var: biçim denetimi, sözlük/dizi dönüşümü, adlı
// ret → MultiBlockError (ValueError alt sınıfı). Diziler C-bitişik float64
// olmalıdır; sessiz kopya/dönüşüm yapılmaz (TypeError).
//
// Durum dizileri SÖZLEŞME yerleşimindedir: (4, ni, nj), ilkel (ρ, u_z, u_r, p).

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <memory>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "ambient_bc.hpp"
#include "fpe.hpp"
#include "mb_exchange.hpp"
#include "mb_grid.hpp"
#include "mb_topology.hpp"
#include "registry.hpp"
#include "span_checked.hpp"

// Dosya kapsamlı FENV (fpe.hpp kuralı): ilk işlev tanımından önce.
HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::mb;  // NOLINT: yalnız bu çeviri birimi
using Array = py::array_t<double, py::array::c_style>;

constexpr std::array<PatchKind, 7> kAllKinds{
    PatchKind::kInterface, PatchKind::kAxis,     PatchKind::kSlipWall,
    PatchKind::kNoSlipWall, PatchKind::kFarField, PatchKind::kPressureOutlet,
    PatchKind::kExternal};

Side parse_side(const std::string& s) {
    for (std::size_t k = 0; k < kNumSides; ++k) {
        if (s == side_name(static_cast<Side>(k))) {
            return static_cast<Side>(k);
        }
    }
    throw MultiBlockError("topoloji/yon", "yüz adı imin|imax|jmin|jmax olmalı; "
                                          "gelen '" + s + "'");
}

PatchKind parse_kind(const std::string& s) {
    for (const PatchKind k : kAllKinds) {
        if (s == kind_name(k)) {
            return k;
        }
    }
    throw MultiBlockError("topoloji/tur", "tanımsız yama türü '" + s + "'");
}

MetricOrigin parse_origin(const std::string& s) {
    if (s == "absolute") {
        return MetricOrigin::kAbsolute;
    }
    if (s == "cell_local") {
        return MetricOrigin::kCellLocal;
    }
    throw MultiBlockError("izgara/koken",
                          "origin 'absolute' ya da 'cell_local' olmalı; gelen '" +
                              s + "'");
}

FarFieldMode parse_mode(const std::string& s) {
    if (s == "characteristic") {
        return FarFieldMode::kCharacteristic;
    }
    if (s == "stagnant") {
        return FarFieldMode::kStagnantReservoir;
    }
    throw MultiBlockError("ortam/kip", "kip 'characteristic' ya da 'stagnant' "
                                       "olmalı; gelen '" + s + "'");
}

// Biçim denetimi: C-bitişik float64 ve beklenen şekil.
Array checked_array(const py::handle& h, const std::vector<std::size_t>& shape,
                    const std::string& what) {
    if (!py::isinstance<Array>(h)) {
        throw py::type_error(what + ": C-bitişik float64 dizi gerekir");
    }
    Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == shape.size();
    for (std::size_t k = 0; ok && k < shape.size(); ++k) {
        ok = static_cast<std::size_t>(a.shape(static_cast<py::ssize_t>(k))) == shape[k];
    }
    if (!ok) {
        std::string s = "(";
        for (std::size_t k = 0; k < shape.size(); ++k) {
            s += (k ? ", " : "") + std::to_string(shape[k]);
        }
        throw MultiBlockError("dizi/boyut", what + ": beklenen şekil " + s + ")");
    }
    return a;
}

Array to_array(const std::vector<double>& v, const std::vector<std::size_t>& shape) {
    Array a(std::vector<py::ssize_t>(shape.begin(), shape.end()));
    std::copy(v.begin(), v.end(), a.mutable_data());
    return a;
}

NodeGrid nodes_from_arrays(const Array& z, const Array& r) {
    if (z.ndim() != 2 || r.ndim() != 2 || z.shape(0) != r.shape(0) ||
        z.shape(1) != r.shape(1) || z.shape(0) < 2 || z.shape(1) < 2) {
        throw MultiBlockError("izgara/boyut",
                              "Z ve R aynı (ni+1, nj+1) şekilli 2B dizi olmalı");
    }
    NodeGrid g;
    g.ni = static_cast<std::size_t>(z.shape(0)) - 1;
    g.nj = static_cast<std::size_t>(z.shape(1)) - 1;
    g.z.assign(z.data(), z.data() + z.size());
    g.r.assign(r.data(), r.data() + r.size());
    return g;
}

py::dict metrics_dict(const BlockMetrics& g) {
    const std::vector<std::size_t> cell{g.ni, g.nj};
    const std::vector<std::size_t> node{g.ni + 1, g.nj + 1};
    py::dict d;
    d["ni"] = g.ni;
    d["nj"] = g.nj;
    d["Z"] = to_array(g.Z, node);
    d["R"] = to_array(g.R, node);
    d["area_planar"] = to_array(g.area_planar, cell);
    d["volume"] = to_array(g.volume, cell);
    d["z_centers"] = to_array(g.z_centers, cell);
    d["r_centers"] = to_array(g.r_centers, cell);
    d["face_i"] = to_array(g.face_i, {g.ni + 1, g.nj, 2});
    d["face_j"] = to_array(g.face_j, {g.ni, g.nj + 1, 2});
    return d;
}

py::dict quality_dict(const BlockQuality& q) {
    py::dict d;
    d["min_area"] = q.min_area;
    d["min_volume"] = q.min_volume;
    d["total_volume"] = q.total_volume;
    d["max_closure_z"] = q.max_closure_z;
    d["max_closure_r"] = q.max_closure_r;
    d["max_skew_deg"] = q.max_skew_deg;
    d["max_growth_i"] = q.max_growth_i;
    d["max_growth_j"] = q.max_growth_j;
    d["max_aspect"] = q.max_aspect;
    return d;
}

QualityLimits make_limits(double closure, double skew, double growth) {
    QualityLimits lim;
    lim.closure = closure;
    lim.skew_deg = skew;
    lim.growth = growth;
    return lim;
}

using BlockSpec = std::tuple<std::string, Array, Array>;
using ConnectionSpec = std::tuple<std::size_t, std::string, std::size_t, std::size_t,
                                  std::size_t, std::size_t>;
using BoundarySpec =
    std::tuple<std::size_t, std::string, std::size_t, std::size_t, std::string>;

std::unique_ptr<MultiBlockDomain> make_domain(
    const std::vector<BlockSpec>& blocks,
    const std::vector<ConnectionSpec>& connections,
    const std::vector<BoundarySpec>& boundaries, const std::string& origin,
    double closure, double skew, double growth) {
    Topology topo;
    std::vector<NodeGrid> nodes;
    nodes.reserve(blocks.size());
    for (const auto& [name, z, r] : blocks) {
        nodes.push_back(nodes_from_arrays(z, r));
        topo.add_block(nodes.back().ni, nodes.back().nj, name);
    }
    for (const auto& [a, side, a_begin, b, b_begin, count] : connections) {
        topo.connect(a, parse_side(side), a_begin, b, b_begin, count);
    }
    for (const auto& [block, side, begin, end, kind] : boundaries) {
        topo.set_boundary(block, parse_side(side), begin, end, parse_kind(kind));
    }
    topo.finalize();
    const std::vector<MetricOrigin> origins(nodes.size(), parse_origin(origin));
    return std::make_unique<MultiBlockDomain>(std::move(topo), std::move(nodes),
                                              origins,
                                              make_limits(closure, skew, growth));
}

// Lüle bloğunun kökeni ayrı seçilir: ürün lülesiyle bit-uyum 'absolute' ister,
// uzun dış bloklar her zaman 'cell_local'dır.
std::unique_ptr<MultiBlockDomain> make_nozzle_plume(
    const Array& z, const Array& r, double jet_length, double far_radius,
    double lip_thickness, double upstream_length, std::size_t ni_jet,
    std::size_t nj_lip, std::size_t nj_ambient, std::size_t ni_upstream,
    bool noslip_walls, const std::string& nozzle_origin, double closure, double skew,
    double growth) {
    PlumeGridParams p;
    p.jet_length = jet_length;
    p.far_radius = far_radius;
    p.lip_thickness = lip_thickness;
    p.upstream_length = upstream_length;
    p.ni_jet = ni_jet;
    p.nj_lip = nj_lip;
    p.nj_ambient = nj_ambient;
    p.ni_upstream = ni_upstream;
    NodeGrid nozzle = nodes_from_arrays(z, r);
    PlumeNodes pn = plume_nodes(nozzle, p);
    Topology topo = plume_topology(nozzle, pn, p, noslip_walls);
    std::vector<NodeGrid> nodes;
    nodes.push_back(std::move(nozzle));
    nodes.push_back(std::move(pn.jet));
    nodes.push_back(std::move(pn.ambient));
    return std::make_unique<MultiBlockDomain>(
        std::move(topo), std::move(nodes),
        std::vector<MetricOrigin>{parse_origin(nozzle_origin),
                                  MetricOrigin::kCellLocal, MetricOrigin::kCellLocal},
        make_limits(closure, skew, growth));
}

std::vector<Array> field_list(const MultiBlockDomain& dom, const py::sequence& seq,
                              std::size_t num_vars, const char* what) {
    const Topology& topo = dom.topology();
    if (py::len(seq) != topo.num_blocks()) {
        throw MultiBlockError("dizi/boyut", std::string(what) +
                                                ": blok başına bir dizi gerekir");
    }
    std::vector<Array> out;
    out.reserve(topo.num_blocks());
    for (std::size_t b = 0; b < topo.num_blocks(); ++b) {
        const BlockExtent& e = topo.extent(b);
        out.push_back(checked_array(
            seq[b],
            num_vars == 1 ? std::vector<std::size_t>{e.ni, e.nj}
                          : std::vector<std::size_t>{num_vars, e.ni, e.nj},
            std::string(what) + "[" + topo.name(b) + "]"));
    }
    return out;
}

void py_fill_ghosts(MultiBlockDomain& dom, const py::sequence& w, double gamma,
                    const Ambient& amb) {
    const std::vector<Array> arrays = field_list(dom, w, kNumVars, "w");
    std::vector<const double*> ptr;
    ptr.reserve(arrays.size());
    for (const Array& a : arrays) {
        ptr.push_back(a.data());
    }
    fill_ghosts(dom, ptr.data(), gamma, amb);
}

Array py_ghosts(const MultiBlockDomain& dom, std::size_t block,
                const std::string& side) {
    const Side s = parse_side(side);
    if (block >= dom.topology().num_blocks()) {
        throw MultiBlockError("topoloji/blok_yok", "blok " + std::to_string(block));
    }
    const std::size_t n = dom.ghosts().count(block, s);
    Array out(std::vector<py::ssize_t>{static_cast<py::ssize_t>(kGhostLayers),
                                       static_cast<py::ssize_t>(kNumVars),
                                       static_cast<py::ssize_t>(n)});
    double* dst = out.mutable_data();
    for (std::size_t g = 0; g < kGhostLayers; ++g) {
        for (std::size_t v = 0; v < kNumVars; ++v) {
            const auto src = dom.ghosts().layer(block, s, g, v);
            std::copy(src.data(), src.data() + n, dst + (g * kNumVars + v) * n);
        }
    }
    return out;
}

void py_set_external(MultiBlockDomain& dom, std::size_t block,
                     const std::string& side, std::size_t begin, const Array& values) {
    const Side s = parse_side(side);
    for (const Patch& p : dom.topology().patches()) {
        if (p.block != block || p.side != s || p.begin != begin) {
            continue;
        }
        if (p.kind != PatchKind::kExternal) {
            throw MultiBlockError("hayalet/yama",
                                  dom.topology().label(block, s) + " yaması '" +
                                      kind_name(p.kind) +
                                      "': yalnız 'external' yama dışarıdan dolar");
        }
        const Array a =
            checked_array(values, {kGhostLayers, kNumVars, p.count()}, "values");
        const double* src = a.data();
        for (std::size_t g = 0; g < kGhostLayers; ++g) {
            for (std::size_t v = 0; v < kNumVars; ++v) {
                const auto dst = dom.ghosts().layer(block, s, g, v);
                for (std::size_t t = 0; t < p.count(); ++t) {
                    dst[p.begin + t] = src[(g * kNumVars + v) * p.count() + t];
                }
            }
        }
        return;
    }
    throw MultiBlockError("hayalet/yama", "bu blok/yüz/başlangıçta yama yok");
}

// Tek katmanlı skaler değişim (şok sensörü çarpanı, ν̃). Arayüz olmayan yüz
// hücreleri `fill` değerini taşır. Dönüş: blok başına {yüz: (n,)}.
py::list py_exchange_scalar(MultiBlockDomain& dom, const py::sequence& fields,
                            double fill) {
    const std::vector<Array> arrays = field_list(dom, fields, 1, "fields");
    std::vector<const double*> ptr;
    for (const Array& a : arrays) {
        ptr.push_back(a.data());
    }
    GhostStore& store = dom.scalar_ghosts();
    store.fill(fill);
    exchange_interfaces(dom.topology(), ptr.data(), store);
    py::list out;
    for (std::size_t b = 0; b < dom.topology().num_blocks(); ++b) {
        py::dict d;
        for (std::size_t s = 0; s < kNumSides; ++s) {
            const Side side = static_cast<Side>(s);
            const auto src = store.layer(b, side, 0, 0);
            Array a(static_cast<py::ssize_t>(src.size()));
            std::copy(src.data(), src.data() + src.size(), a.mutable_data());
            d[side_name(side)] = a;
        }
        out.append(d);
    }
    return out;
}

py::tuple py_interface_flux_defect(const MultiBlockDomain& dom,
                                   const py::sequence& flux_i,
                                   const py::sequence& flux_j, bool impose) {
    const Topology& topo = dom.topology();
    if (py::len(flux_i) != topo.num_blocks() || py::len(flux_j) != topo.num_blocks()) {
        throw MultiBlockError("dizi/boyut", "blok başına flux_i ve flux_j gerekir");
    }
    std::vector<Array> keep;  // görünümler çağrı boyunca yaşasın
    std::vector<FaceFluxView> view(topo.num_blocks());
    for (std::size_t b = 0; b < topo.num_blocks(); ++b) {
        const BlockExtent& e = topo.extent(b);
        keep.push_back(checked_array(flux_i[b], {kNumVars, e.ni + 1, e.nj}, "flux_i"));
        view[b].flux_i = impose ? keep.back().mutable_data()
                                : const_cast<double*>(keep.back().data());
        keep.push_back(checked_array(flux_j[b], {kNumVars, e.ni, e.nj + 1}, "flux_j"));
        view[b].flux_j = impose ? keep.back().mutable_data()
                                : const_cast<double*>(keep.back().data());
    }
    const std::array<double, kNumVars> d = interface_flux_defect(topo, view, impose);
    return py::make_tuple(d[0], d[1], d[2], d[3]);
}

py::list py_patches(const MultiBlockDomain& dom) {
    py::list out;
    for (const Patch& p : dom.topology().patches()) {
        py::dict d;
        d["block"] = p.block;
        d["side"] = side_name(p.side);
        d["begin"] = p.begin;
        d["end"] = p.end;
        d["kind"] = kind_name(p.kind);
        if (p.kind == PatchKind::kInterface) {
            d["donor_block"] = p.donor_block;
            d["donor_begin"] = p.donor_begin;
        }
        out.append(d);
    }
    return out;
}

py::dict py_quality(const MultiBlockDomain& dom) {
    py::dict d;
    for (std::size_t b = 0; b < dom.topology().num_blocks(); ++b) {
        d[py::str(dom.topology().name(b))] = quality_dict(dom.quality(b));
    }
    d["interface_growth"] = dom.interface_growth();
    return d;
}

// Nokta işlevlerinin dizi sarmalı: w (4, n), nz/nr (n) → (4, n).
template <class Fn>
Array map_states(const char* what, const Array& w, const Array& nz, const Array& nr,
                 double gamma, Fn&& fn) {
    require_gamma(gamma);
    if (w.ndim() != 2 || w.shape(0) != static_cast<py::ssize_t>(kNumVars)) {
        throw MultiBlockError("dizi/boyut", std::string(what) + ": w (4, n) olmalı");
    }
    const std::size_t n = static_cast<std::size_t>(w.shape(1));
    checked_array(nz, {n}, "nz");
    checked_array(nr, {n}, "nr");
    Array out(std::vector<py::ssize_t>{static_cast<py::ssize_t>(kNumVars),
                                       static_cast<py::ssize_t>(n)});
    const double* src = w.data();
    double* dst = out.mutable_data();
    for (std::size_t t = 0; t < n; ++t) {
        const Prim wi{src[t], src[n + t], src[2 * n + t], src[3 * n + t]};
        if (!physical(wi)) {
            throw MultiBlockError("durum/fiziksel_degil",
                                  std::string(what) + ": " + std::to_string(t) +
                                      ". durum fiziksel değil");
        }
        const Prim wb = fn(wi, nz.data()[t], nr.data()[t], t);
        for (std::size_t v = 0; v < kNumVars; ++v) {
            dst[v * n + t] = wb[v];
        }
    }
    return out;
}

Array py_far_field_state(const Array& w, const Ambient& amb, const Array& nz,
                         const Array& nr, double gamma) {
    HRMA_FPE_SCOPE(guard, "ambient_bc.far_field_state");
    Array out = map_states("far_field_state", w, nz, nr, gamma,
                           [&](const Prim& wi, double z, double r, std::size_t) {
                               return far_field_state(wi, amb, z, r, gamma);
                           });
    guard.finish();
    return out;
}

Array py_pressure_outlet_state(const Array& w, const Ambient& amb, const Array& nz,
                               const Array& nr, double gamma) {
    HRMA_FPE_SCOPE(guard, "ambient_bc.pressure_outlet_state");
    Array out = map_states("pressure_outlet_state", w, nz, nr, gamma,
                           [&](const Prim& wi, double z, double r, std::size_t) {
                               return pressure_outlet_state(wi, amb, z, r, gamma);
                           });
    guard.finish();
    return out;
}

Array py_slip_wall_flux(const Array& w, const Array& nz, const Array& nr,
                        const Array& area, bool max_side, double gamma) {
    HRMA_FPE_SCOPE(guard, "ambient_bc.slip_wall_flux");
    checked_array(area, {static_cast<std::size_t>(nz.size())}, "area");
    Array out = map_states("slip_wall_flux", w, nz, nr, gamma,
                           [&](const Prim& wi, double z, double r, std::size_t t) {
                               return slip_wall_flux(wi, z, r, area.data()[t],
                                                     max_side, gamma);
                           });
    guard.finish();
    return out;
}

void bind_multiblock(py::module_& root) {
    py::module_ m = root.def_submodule(
        "multiblock", "Çok bloklu eksenel simetrik ızgara, hayalet değişimi, ortam "
                      "sınır koşulları (COKBLOK)");
    py::register_exception<MultiBlockError>(m, "MultiBlockError", PyExc_ValueError);
    m.attr("GHOST_LAYERS") = kGhostLayers;
    const QualityLimits lim;
    m.attr("CLOSURE_TOL") = lim.closure;
    m.attr("MAX_SKEW_DEG") = lim.skew_deg;
    m.attr("MAX_GROWTH") = lim.growth;

    m.def(
        "axisym_metrics",
        [](const Array& z, const Array& r, const std::string& origin) {
            return metrics_dict(
                compute_metrics(nodes_from_arrays(z, r), parse_origin(origin), "blok"));
        },
        py::arg("Z").noconvert(), py::arg("R").noconvert(),
        py::arg("origin") = "absolute",
        "AxisymGrid alanları; origin='absolute' Python ile bit-aynı.");
    m.def(
        "nozzle_nodes",
        [](const std::vector<double>& z_mm, const std::vector<double>& r_mm,
           std::size_t ni, std::size_t nj) {
            const NodeGrid g = nozzle_nodes(z_mm, r_mm, ni, nj);
            return py::make_tuple(to_array(g.z, {ni + 1, nj + 1}),
                                  to_array(g.r, {ni + 1, nj + 1}));
        },
        py::arg("z_mm"), py::arg("r_mm"), py::arg("ni"), py::arg("nj"),
        "build_nozzle_grid düğümleri (düzgün radyal dağılım) [m].");
    m.def("geometric_fractions", &geometric_fractions, py::arg("first_over_length"),
          py::arg("n"));

    py::class_<Ambient>(m, "Ambient")
        .def(py::init([](double p, double t, double gas_constant, double coflow,
                         const std::string& mode) {
                 return make_ambient(p, t, gas_constant, coflow, parse_mode(mode));
             }),
             py::arg("p"), py::arg("T"), py::arg("R"), py::kw_only(),
             py::arg("coflow") = 0.0, py::arg("mode") = "characteristic")
        .def_property_readonly("state", [](const Ambient& a) {
            return py::make_tuple(a.state[0], a.state[1], a.state[2], a.state[3]);
        });
    m.def("far_field_state", &py_far_field_state, py::arg("w").noconvert(),
          py::arg("ambient"), py::arg("nz").noconvert(), py::arg("nr").noconvert(),
          py::arg("gamma"));
    m.def("pressure_outlet_state", &py_pressure_outlet_state, py::arg("w").noconvert(),
          py::arg("ambient"), py::arg("nz").noconvert(), py::arg("nr").noconvert(),
          py::arg("gamma"));
    m.def("slip_wall_flux", &py_slip_wall_flux, py::arg("w").noconvert(),
          py::arg("nz").noconvert(), py::arg("nr").noconvert(),
          py::arg("area").noconvert(), py::arg("max_side"), py::arg("gamma"));

    py::class_<MultiBlockDomain>(m, "Domain")
        .def(py::init(&make_domain), py::arg("blocks"), py::arg("connections"),
             py::arg("boundaries"), py::kw_only(), py::arg("origin") = "cell_local",
             py::arg("closure_tol") = lim.closure,
             py::arg("max_skew_deg") = lim.skew_deg,
             py::arg("max_growth") = lim.growth)
        .def_property_readonly("num_blocks",
                               [](const MultiBlockDomain& d) {
                                   return d.topology().num_blocks();
                               })
        .def_property_readonly("names",
                               [](const MultiBlockDomain& d) {
                                   std::vector<std::string> v;
                                   for (std::size_t b = 0;
                                        b < d.topology().num_blocks(); ++b) {
                                       v.push_back(d.topology().name(b));
                                   }
                                   return v;
                               })
        .def("grid",
             [](const MultiBlockDomain& d, std::size_t b) {
                 return metrics_dict(d.grid(b));
             })
        .def("quality", &py_quality)
        .def("patches", &py_patches)
        .def("fill_ghosts", &py_fill_ghosts, py::arg("w"), py::arg("gamma"),
             py::arg("ambient"))
        .def("ghosts", &py_ghosts, py::arg("block"), py::arg("side"))
        .def("set_external", &py_set_external, py::arg("block"), py::arg("side"),
             py::arg("begin"), py::arg("values").noconvert())
        .def("exchange_scalar", &py_exchange_scalar, py::arg("fields"),
             py::arg("fill"))
        .def("interface_flux_defect", &py_interface_flux_defect, py::arg("flux_i"),
             py::arg("flux_j"), py::arg("impose") = false);

    m.def("nozzle_plume", &make_nozzle_plume, py::arg("Z").noconvert(),
          py::arg("R").noconvert(), py::kw_only(), py::arg("jet_length"),
          py::arg("far_radius"), py::arg("lip_thickness"),
          py::arg("upstream_length") = 0.0, py::arg("ni_jet"),
          py::arg("nj_lip") = 0, py::arg("nj_ambient"), py::arg("ni_upstream") = 0,
          py::arg("noslip_walls") = false,
          py::arg("nozzle_origin") = "absolute",
          py::arg("closure_tol") = lim.closure, py::arg("max_skew_deg") = lim.skew_deg,
          py::arg("max_growth") = lim.growth,
          "Üç blok: 0 lüle içi, 1 çıkış ardındaki jet (dudak arkası dahil), 2 ortam.");
}

}  // namespace

REGISTER_BINDINGS(bind_multiblock)
