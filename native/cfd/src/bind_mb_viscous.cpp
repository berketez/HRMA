// bind_mb_viscous.cpp — hrma_cfd_native.viscous_jet: çok bloklu viskoz + SA/SST jet
// çözücüsü (mb_viscous.hpp). Dizi sözleşmesi bind_solver.cpp ile aynı: durum
// blok listesi, (ni, nj, 4) float64 C-bitişik; ν̃ ve duvar uzaklığı (ni, nj).
// advance() koşu boyunca GIL'i bırakır; nesne tek iş parçacığında kullanılır.

#include <pybind11/functional.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "mb_viscous.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::solver;  // NOLINT: yalnız bu çeviri birimi
namespace mb = hrma::native::mb;
namespace viscous = hrma::native::viscous;
using Array = py::array_t<double, py::array::c_style>;

class Busy {
public:
    explicit Busy(std::atomic_flag& f) : flag_(f) {
        if (flag_.test_and_set()) {
            throw std::runtime_error("ViscousJetSolver aynı anda iki kez kullanılamaz");
        }
    }
    Busy(const Busy&) = delete;
    Busy& operator=(const Busy&) = delete;
    ~Busy() { flag_.clear(); }

private:
    std::atomic_flag& flag_;
};

Array checked(const py::handle& h, const std::vector<std::size_t>& shape, const std::string& name) {
    if (!py::isinstance<Array>(h)) {
        throw py::type_error(name + ": float64 C-bitişik NumPy dizisi olmalı");
    }
    Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == shape.size();
    for (std::size_t k = 0; ok && k < shape.size(); ++k) {
        ok = static_cast<std::size_t>(a.shape(static_cast<py::ssize_t>(k))) == shape[k];
    }
    if (!ok) {
        throw py::value_error(name + ": şekil blokla uyuşmuyor");
    }
    return a;
}

InletSpec inlet_of(const py::dict& d) {
    InletSpec s;
    if (d.contains("state")) {
        if (d.size() != 1) {
            throw py::value_error("inlet: 'state' tek başına verilir");
        }
        s.reservoir = false;
        const auto w = d["state"].cast<std::array<double, 4>>();
        s.fixed = mb::Prim{w[0], w[1], w[2], w[3]};
        return s;
    }
    if (d.size() != 3 || !d.contains("R") || !d.contains("P0") || !d.contains("T0")) {
        throw py::value_error("inlet: {'state': (ρ, u_z, u_r, p)} ya da {'R','P0','T0'} gerekir");
    }
    s.R = d["R"].cast<double>();
    s.P0 = d["P0"].cast<double>();
    s.T0 = d["T0"].cast<double>();
    return s;
}

class PyViscousJet {
public:
    PyViscousJet(const mb::MultiBlockDomain& dom, const mb::Ambient& ambient,
                 const py::dict& inlet, const viscous::GasTransport& transport, double R,
                 const std::string& turbulence, const py::object& wall_distance,
                 double ratio_inlet, double ratio_ambient, double c5, const std::string& backflow,
                 const py::object& sst)
        : kernel_(dom, jet(ambient, inlet, transport, backflow),
                  config(dom, transport, R, turbulence, wall_distance, ratio_inlet, ratio_ambient,
                         c5, sst)) {}

    void set_state(const py::sequence& U, const py::object& nu_tilde, double time,
                   const py::object& k, const py::object& omega) {
        const Busy lock(busy_);
        const std::vector<Array> u = blocks(U, 4, "U");
        for (std::size_t b = 0; b < u.size(); ++b) {
            const std::size_t n = kernel_.ni(b) * kernel_.nj(b);
            const double* src = u[b].data();
            double* dst = kernel_.state(b).data();
            for (std::size_t c = 0; c < n; ++c) {
                for (std::size_t v = 0; v < 4; ++v) {
                    dst[v * n + c] = src[4 * c + v];
                }
            }
        }
        if (!nu_tilde.is_none()) {
            if (!kernel_.turbulent()) {
                throw py::value_error("nu_tilde yalnız turbulence='sa' ile verilir");
            }
            const std::vector<Array> nt = blocks(nu_tilde.cast<py::sequence>(), 0, "nu_tilde");
            for (std::size_t b = 0; b < nt.size(); ++b) {
                std::copy(nt[b].data(), nt[b].data() + nt[b].size(), kernel_.nu_tilde(b).begin());
            }
        } else if (kernel_.turbulent()) {
            kernel_.initialize_turbulence();
        }
        if (k.is_none() != omega.is_none() || (!k.is_none() && !kernel_.sst())) {
            throw py::value_error("k ve omega birlikte ve yalnız turbulence='sst' ile verilir");
        }
        if (!k.is_none()) {
            const std::vector<Array> a = blocks(k.cast<py::sequence>(), 0, "k");
            const std::vector<Array> w = blocks(omega.cast<py::sequence>(), 0, "omega");
            for (std::size_t b = 0; b < a.size(); ++b) {
                std::copy(a[b].data(), a[b].data() + a[b].size(), kernel_.turbulent_k(b).begin());
                std::copy(w[b].data(), w[b].data() + w[b].size(),
                          kernel_.turbulent_omega(b).begin());
            }
        } else if (kernel_.sst()) {
            kernel_.initialize_turbulence();
        }
        kernel_.loaded(time);
    }

    py::list state() {
        const Busy lock(busy_);
        return gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.state(b); }, 4);
    }
    py::list nu_tilde() {
        const Busy lock(busy_);
        return gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.nu_tilde(b); }, 0);
    }
    py::list turbulent_k() {
        const Busy lock(busy_);
        require_sst();
        return gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.turbulent_k(b); }, 0);
    }
    py::list turbulent_omega() {
        const Busy lock(busy_);
        require_sst();
        return gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.turbulent_omega(b); }, 0);
    }
    py::list mean_sum() {
        const Busy lock(busy_);
        return gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.mean_sum(b); }, kViscMeanFields);
    }
    void reset_mean() {
        const Busy lock(busy_);
        kernel_.reset_mean();
    }

    // Viskoz ve SA hızları; durum değişmez.
    py::dict viscous_rate() {
        const Busy lock(busy_);
        kernel_.evaluate();
        py::dict d;
        d["rate"] = gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.viscous_rate(b); }, 4);
        d["nu_rate"] = gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.nu_rate(b); }, 0);
        d["mu_t"] = gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.eddy_viscosity(b); }, 0);
        d["gradients"] = gather([this](std::size_t b) -> const std::vector<double>& {
            return kernel_.gradients(b); }, kernel_.gradient_fields());
        if (kernel_.sst()) {
            d["k_rate"] = gather([this](std::size_t b) -> const std::vector<double>& {
                return kernel_.k_rate(b); }, 0);
            d["omega_rate"] = gather([this](std::size_t b) -> const std::vector<double>& {
                return kernel_.omega_rate(b); }, 0);
            d["f1"] = gather([this](std::size_t b) -> const std::vector<double>& {
                return kernel_.blending_f1(b); }, 0);
        }
        return d;
    }
    // Euler kütle akısı denetimi (J1v, J3v).
    py::dict euler_monitors() {
        const Busy lock(busy_);
        kernel_.euler_residual(true);
        py::dict d;
        d["flux_defect"] = kernel_.max_flux_defect();
        d["mass_in"] = kernel_.mass_flux_i(0, 0);
        d["mass_exit"] = kernel_.mass_flux_i(0, kernel_.ni(0));
        return d;
    }

    py::dict advance(double t_end, long max_steps, double cfl, long ramp_steps,
                     long first_order_steps, bool local_dt, std::optional<double> average_from,
                     const py::object& progress, double interval_s, double budget_s) {
        const Busy lock(busy_);
        ViscousMarchSettings s;
        s.t_end = t_end;
        s.max_steps = max_steps;
        s.cfl = cfl;
        s.ramp_steps = ramp_steps;
        s.first_order_steps = first_order_steps;
        s.local_dt = local_dt;
        if (average_from) {
            s.average_from = *average_from;
        }
        RunControl c;
        c.interval_s = interval_s;
        c.time_budget_s = budget_s;
        if (!progress.is_none()) {
            c.progress = [&progress](const RunProgress& p) {
                const py::gil_scoped_acquire gil;
                const py::object r = progress(p.evaluations, p.time, p.elapsed_s);
                return !(py::isinstance<py::bool_>(r) && !r.cast<bool>());
            };
        }
        ViscousMarchReport r;
        {
            const py::gil_scoped_release release;
            r = kernel_.advance(s, c);
        }
        py::dict d;
        d["steps"] = r.steps;
        d["reason"] = r.reason;
        d["runtime_s"] = r.seconds;
        d["dt"] = r.dt_last;
        d["change"] = r.change;
        d["time"] = kernel_.time();
        d["total_steps"] = kernel_.step_count();
        d["mean_weight"] = kernel_.mean_weight();
        d["flux_defect"] = kernel_.max_flux_defect();
        return d;
    }

private:
    static JetConfig jet(const mb::Ambient& a, const py::dict& inlet,
                         const viscous::GasTransport& t, const std::string& backflow) {
        if (backflow != "impedance" && backflow != "far_field") {
            throw py::value_error("outlet_backflow 'impedance' ya da 'far_field' olmalı");
        }
        JetConfig c;
        c.gamma = t.gamma;
        c.ambient = a;
        c.inlet = inlet_of(inlet);
        c.backflow = backflow == "impedance" ? OutletBackflow::kImpedance
                                             : OutletBackflow::kFarField;
        return c;
    }
    static ViscousJetConfig config(const mb::MultiBlockDomain& dom,
                                   const viscous::GasTransport& t, double R,
                                   const std::string& turbulence, const py::object& distance,
                                   double ri, double ra, double c5, const py::object& sst) {
        if (turbulence != "laminar" && turbulence != "sa" && turbulence != "sst") {
            throw py::value_error("turbulence 'laminar', 'sa' ya da 'sst' olmalı");
        }
        ViscousJetConfig c;
        c.transport = t;
        c.R = R;
        c.turbulent = turbulence == "sa";
        c.sst = turbulence == "sst";
        if (c.sst == sst.is_none()) {
            throw py::value_error("sst={'k_inlet','omega_inlet','k_ambient','omega_ambient'} "
                                  "turbulence='sst' ile ve yalnız onunla verilir");
        }
        if (!c.turbulent && !c.sst) {
            return c;
        }
        if (c.sst) {
            const py::dict q = sst.cast<py::dict>();
            for (const char* key : {"k_inlet", "omega_inlet", "k_ambient", "omega_ambient"}) {
                if (q.size() != 4 || !q.contains(key)) {
                    throw py::value_error("sst: tam olarak k_inlet, omega_inlet, k_ambient ve "
                                          "omega_ambient verilir");
                }
            }
            c.k_inlet = q["k_inlet"].cast<double>();
            c.omega_inlet = q["omega_inlet"].cast<double>();
            c.k_ambient = q["k_ambient"].cast<double>();
            c.omega_ambient = q["omega_ambient"].cast<double>();
        } else {
            c.c5 = c5;
            c.nu_ratio_inlet = ri;
            c.nu_ratio_ambient = ra;
        }
        if (distance.is_none()) {
            throw py::value_error("turbulence='" + turbulence +
                                  "': wall_distance (blok listesi) gerekir");
        }
        const py::sequence seq = distance.cast<py::sequence>();
        const mb::Topology& topo = dom.topology();
        if (py::len(seq) != topo.num_blocks()) {
            throw py::value_error("wall_distance: blok başına bir dizi gerekir");
        }
        for (std::size_t b = 0; b < topo.num_blocks(); ++b) {
            const Array a = checked(seq[b], {topo.extent(b).ni, topo.extent(b).nj},
                                    "wall_distance");
            c.wall_distance.emplace_back(a.data(), a.data() + a.size());
        }
        return c;
    }

    void require_sst() const {
        if (!kernel_.sst()) {
            throw std::logic_error("k ve omega yalnız turbulence='sst' ile vardır");
        }
    }
    std::vector<Array> blocks(const py::sequence& seq, std::size_t nv, const char* name) const {
        if (py::len(seq) != kernel_.num_blocks()) {
            throw py::value_error(std::string(name) + ": blok başına bir dizi gerekir");
        }
        std::vector<Array> out;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            std::vector<std::size_t> shape{kernel_.ni(b), kernel_.nj(b)};
            if (nv != 0) {
                shape.push_back(nv);
            }
            out.push_back(checked(seq[b], shape, name));
        }
        return out;
    }
    template <class F>
    py::list gather(F get, std::size_t nv) const {
        py::list out;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            const std::vector<double>& s = get(b);
            const std::size_t n = kernel_.ni(b) * kernel_.nj(b);
            std::vector<py::ssize_t> shape{static_cast<py::ssize_t>(kernel_.ni(b)),
                                           static_cast<py::ssize_t>(kernel_.nj(b))};
            const std::size_t m = nv == 0 ? 1 : nv;
            if (nv != 0) {
                shape.push_back(static_cast<py::ssize_t>(nv));
            }
            Array a(shape);
            double* dst = a.mutable_data();
            for (std::size_t c = 0; c < n; ++c) {
                for (std::size_t v = 0; v < m; ++v) {
                    dst[m * c + v] = s[v * n + c];
                }
            }
            out.append(a);
        }
        return out;
    }

    MultiBlockViscous kernel_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

void bind_mb_viscous(py::module_& root) {
    py::module_ m = root.def_submodule("viscous_jet", "Çok bloklu viskoz + SA ya da SST lüle/jet çözücüsü");
    m.attr("SA_COMP_C5") = 3.5;  // Spalart, AIAA 2000-2306 (NASA TMR spalart.html)
    py::class_<PyViscousJet>(m, "ViscousJetSolver")
        .def(py::init<const mb::MultiBlockDomain&, const mb::Ambient&, const py::dict&,
                      const viscous::GasTransport&, double, const std::string&,
                      const py::object&, double, double, double, const std::string&,
                      const py::object&>(),
             py::arg("domain"), py::kw_only(), py::arg("ambient"), py::arg("inlet"),
             py::arg("transport"), py::arg("R"), py::arg("turbulence"),
             py::arg("wall_distance") = py::none(), py::arg("nu_ratio_inlet") = 3.0,
             py::arg("nu_ratio_ambient") = 3.0, py::arg("compressibility_c5") = 0.0,
             py::arg("outlet_backflow") = "impedance", py::arg("sst") = py::none())
        .def("set_state", &PyViscousJet::set_state, py::arg("U"), py::kw_only(),
             py::arg("nu_tilde") = py::none(), py::arg("time") = 0.0,
             py::arg("k") = py::none(), py::arg("omega") = py::none())
        .def("state", &PyViscousJet::state)
        .def("nu_tilde", &PyViscousJet::nu_tilde)
        .def("k", &PyViscousJet::turbulent_k)
        .def("omega", &PyViscousJet::turbulent_omega)
        .def("mean_sum", &PyViscousJet::mean_sum,
             "Δt ağırlıklı toplam: ρ, u_z, u_r, p, Mach, p/ρ, μ_t, ν̃ (SST'de son alan k)")
        .def("reset_mean", &PyViscousJet::reset_mean)
        .def("viscous_rate", &PyViscousJet::viscous_rate)
        .def("euler_monitors", &PyViscousJet::euler_monitors)
        .def("advance", &PyViscousJet::advance, py::kw_only(), py::arg("t_end") = 0.0,
             py::arg("max_steps"), py::arg("cfl"), py::arg("ramp_steps") = 1,
             py::arg("first_order_steps") = 0, py::arg("local_dt") = false,
             py::arg("average_from") = py::none(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0);
}

}  // namespace

REGISTER_BINDINGS(bind_mb_viscous)
