// bind_sst.cpp — SST-2003m'in Python bağlaması: kaynak terimleri (sst.hpp) ve
// 2B taşınım işleci (sst_transport.hpp). Kaynak dizileri float64, C-bitişik, 1B
// ve aynı uzunlukta; taşınımınkiler (ni, nj). Tanım dışı girdi ValueError.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <initializer_list>
#include <optional>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "gradients.hpp"
#include "registry.hpp"
#include "sst.hpp"
#include "sst_transport.hpp"
#include "viscous_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::viscous;
using Array = py::array_t<double, py::array::c_style>;

ConstField column(const Array& a, py::ssize_t n, const char* name) {
    if (a.ndim() != 1 || a.shape(0) != n) {
        throw InvalidInput(std::string(name) + ": 1B ve " + std::to_string(n) +
                           " uzunlukta olmalı");
    }
    return ConstField(a.data(), static_cast<Index>(n));
}

struct Columns {
    ConstField rho, k, omega, mu, strain, cross, d;
    Index n = 0;
    Columns(const Array& r, const Array& kk, const Array& w, const Array& m, const Array& s,
            const Array& c, const Array& y) {
        const py::ssize_t len = r.ndim() == 1 ? r.shape(0) : -1;
        rho = column(r, len, "rho");
        k = column(kk, len, "k");
        omega = column(w, len, "omega");
        mu = column(m, len, "mu");
        strain = column(s, len, "strain");
        cross = column(c, len, "cross");
        d = column(y, len, "wall_distance");
        n = static_cast<Index>(len);
        require_positive(rho, "rho");
        require_positive(omega, "omega");
        require_positive(mu, "mu");
        require_positive(d, "wall_distance");
        require_finite(k, "k");
        require_finite(strain, "strain");
        require_finite(cross, "cross");
        for (Index q = 0; q < n; ++q) {
            if (k[q] < 0.0 || strain[q] < 0.0) {
                throw InvalidInput("k ve strain negatif olamaz (nokta " + std::to_string(q) +
                                   ")");
            }
        }
    }
    SstPoint at(Index q) const {
        return SstPoint{rho[q], k[q], omega[q], mu[q], strain[q], cross[q], d[q]};
    }
};

py::dict source(const Array& r, const Array& k, const Array& w, const Array& m, const Array& s,
                const Array& c, const Array& y) {
    const Columns in(r, k, w, m, s, c, y);
    struct Out {
        const char* name;
        double SstSource::* field;
    };
    static constexpr Out outs[] = {
        {"f1", &SstSource::f1},           {"f2", &SstSource::f2},
        {"mu_t", &SstSource::mu_t},       {"sigma_k", &SstSource::sigma_k},
        {"sigma_w", &SstSource::sigma_w}, {"production_k", &SstSource::production_k},
        {"destruction_k", &SstSource::destruction_k},
        {"production_w", &SstSource::production_w},
        {"destruction_w", &SstSource::destruction_w},
        {"cross_w", &SstSource::cross_w}, {"diag_k", &SstSource::diag_k},
        {"diag_w", &SstSource::diag_w}};
    py::dict d;
    for (const Out& o : outs) {
        Array a(static_cast<py::ssize_t>(in.n));
        double* dst = a.mutable_data();
        for (Index q = 0; q < in.n; ++q) {
            dst[q] = sst_source(in.at(q)).*(o.field);
            if (!finite_bits(dst[q])) {
                throw InvalidInput(std::string("SST ") + o.name + " sonlu değil (nokta " +
                                   std::to_string(q) + ")");
            }
        }
        d[o.name] = a;
    }
    return d;
}

py::tuple integrate(const Array& r, const Array& k, const Array& w, const Array& m,
                    const Array& s, const Array& c, const Array& y, double dt, long steps) {
    if (!finite_bits(dt) || !(dt > 0.0) || steps < 1) {
        throw InvalidInput("dt > 0 ve steps ≥ 1 olmalı");
    }
    const Columns in(r, k, w, m, s, c, y);
    Array ka(static_cast<py::ssize_t>(in.n)), wa(static_cast<py::ssize_t>(in.n));
    for (Index q = 0; q < in.n; ++q) {
        SstPoint p = in.at(q);
        for (long n = 0; n < steps; ++n) {
            sst_point_implicit(p, dt);
        }
        if (!finite_bits(p.k) || !finite_bits(p.omega)) {
            throw InvalidInput("SST adımı sonlu değil (nokta " + std::to_string(q) + ")");
        }
        ka.mutable_data()[q] = p.k;
        wa.mutable_data()[q] = p.omega;
    }
    return py::make_tuple(ka, wa);
}

py::dict constants() {
    py::dict d;
    d["beta_star"] = sst::beta_star;
    d["a1"] = sst::a1;
    d["kappa"] = sst::kappa;
    d["sigma_k1"] = sst::sigma_k1;
    d["sigma_w1"] = sst::sigma_w1;
    d["beta1"] = sst::beta1;
    d["gamma1"] = sst::gamma1;
    d["sigma_k2"] = sst::sigma_k2;
    d["sigma_w2"] = sst::sigma_w2;
    d["beta2"] = sst::beta2;
    d["gamma2"] = sst::gamma2;
    d["production_limit"] = sst::production_limit;
    d["cd_floor"] = sst::cd_floor;
    d["variant"] = "SST-2003m";
    return d;
}

// --- 2B taşınım işleci -------------------------------------------------------

using Optional = std::optional<Array>;

ConstField in(const Array& a, std::initializer_list<Index> shape, const char* name) {
    bool same = static_cast<std::size_t>(a.ndim()) == shape.size();
    py::ssize_t q = 0;
    for (const Index n : shape) {
        same = same && q < a.ndim() && static_cast<Index>(a.shape(q)) == n;
        ++q;
    }
    if (!same) {
        throw InvalidInput(std::string(name) + ": dizi biçimi ağla uyuşmuyor");
    }
    return ConstField(a.data(), static_cast<Index>(a.size()));
}
ConstField in(const Optional& a, std::initializer_list<Index> shape, const char* name) {
    return a ? in(*a, shape, name) : ConstField{};
}
Array field2(Index a, Index b) {
    return Array({static_cast<py::ssize_t>(a), static_cast<py::ssize_t>(b)});
}
Field out(Array& a) { return Field(a.mutable_data(), static_cast<Index>(a.size())); }

SaScheme parse_scheme(const std::string& s) {
    if (s == "upwind1") {
        return SaScheme::upwind1;
    }
    if (s == "muscl2") {
        return SaScheme::muscl2;
    }
    throw InvalidInput("scheme 'upwind1' ya da 'muscl2' olmalı; gelen '" + s + "'");
}

py::dict op_residual(SstOperator& op, const Array& U, const GasTransport& transport, double R,
                     const Array& k, const Array& omega, const Array& strain,
                     const Array& wall_distance, const Array& mfi, const Array& mfj,
                     const Optional& inlet_k, const Optional& inlet_omega,
                     const Optional& mu_wall, const Optional& wall_omega,
                     const std::string& scheme, bool corrected, bool accelerated) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    SstInputs v;
    v.u = ConsView::from(in(U, {4, ni, nj}, "U").data(), g.cells());
    v.transport = transport;
    v.R = R;
    v.k = in(k, {ni, nj}, "k");
    v.omega = in(omega, {ni, nj}, "omega");
    v.strain = in(strain, {ni, nj}, "strain");
    v.wall_distance = in(wall_distance, {ni, nj}, "wall_distance");
    v.mass_flux_i = in(mfi, {ni + 1, nj}, "mass_flux_i");
    v.mass_flux_j = in(mfj, {ni, nj + 1}, "mass_flux_j");
    v.inlet_k = in(inlet_k, {nj}, "inlet_k");
    v.inlet_omega = in(inlet_omega, {nj}, "inlet_omega");
    v.mu_wall = in(mu_wall, {ni}, "mu_wall");
    v.wall_omega = in(wall_omega, {ni}, "wall_omega");
    v.scheme = parse_scheme(scheme);
    v.sweeps.accelerated = accelerated;
    v.corrected = corrected;
    static constexpr const char* names[kSstViews] = {
        "residual_k", "residual_omega", "convective_k", "convective_omega", "diffusive_k",
        "diffusive_omega", "production_k", "destruction_k", "production_omega",
        "destruction_omega", "cross_omega", "f1", "mu_t", "diag_k", "diag_omega"};
    std::vector<Array> a;
    for (Index q = 0; q < kSstViews; ++q) {
        a.push_back(field2(ni, nj));
    }
    op.residual(v, SstViews{out(a[0]), out(a[1]), out(a[2]), out(a[3]), out(a[4]), out(a[5]),
                            out(a[6]), out(a[7]), out(a[8]), out(a[9]), out(a[10]), out(a[11]),
                            out(a[12]), out(a[13]), out(a[14])});
    py::dict d;
    for (Index q = 0; q < kSstViews; ++q) {
        d[names[q]] = a[q];
    }
    d["norm_k"] = sst_residual_norm(g, out(a[0]), out(a[7]));
    d["norm_omega"] = sst_residual_norm(g, out(a[1]), out(a[9]));
    return d;
}

Array op_delta(SstOperator& op, const std::string& field, const Array& rho, const Array& dt,
               const Array& diag, const Array& residual, const Array& mfi, const Array& mfj,
               int sweeps) {
    if (field != "k" && field != "omega") {
        throw InvalidInput("field 'k' ya da 'omega' olmalı");
    }
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    SstImplicitInputs v;
    v.rho = in(rho, {ni, nj}, "rho");
    v.dt = in(dt, {ni, nj}, "dt");
    v.diag = in(diag, {ni, nj}, "diag");
    v.residual = in(residual, {ni, nj}, "residual");
    v.mass_flux_i = in(mfi, {ni + 1, nj}, "mass_flux_i");
    v.mass_flux_j = in(mfj, {ni, nj + 1}, "mass_flux_j");
    v.sweeps = sweeps;
    Array d = field2(ni, nj);
    op.implicit_delta(v, field == "omega", out(d));
    return d;
}

Array positive_update(const Array& phi, const Array& delta, double theta) {
    if (!(theta >= 0.0) || !(theta < 1.0)) {
        throw InvalidInput("theta [0, 1) aralığında olmalı");
    }
    if (phi.size() != delta.size() || phi.ndim() != 2 || delta.ndim() != 2) {
        throw InvalidInput("phi ve delta aynı (ni, nj) biçiminde olmalı");
    }
    const ConstField p(phi.data(), static_cast<Index>(phi.size()));
    const ConstField q(delta.data(), static_cast<Index>(delta.size()));
    require_finite(p, "phi");
    require_finite(q, "delta");
    Array r = field2(static_cast<Index>(phi.shape(0)), static_cast<Index>(phi.shape(1)));
    Field o = out(r);
    for (Index c = 0; c < p.size(); ++c) {
        if (p[c] < 0.0) {
            throw InvalidInput("phi negatif olamaz");
        }
        o[c] = sst_positive_update(p[c], q[c], theta);
    }
    return r;
}

void bind_transport(py::module_& m) {
    const auto nc = [](const char* n) { return py::arg(n).noconvert(); };
    const auto opt = [](const char* n) { return py::arg(n).noconvert() = py::none(); };
    py::class_<SstOperator>(m, "SstOperator",
                            "Izgara başına k-ω SST taşınım işleci (geometri ViscousOperator'ın)")
        .def(py::init([](const ViscousOperator& v) { return SstOperator(v.shared_geometry()); }),
             py::arg("viscous_operator"))
        .def("residual", &op_residual, nc("U"), py::arg("transport"), py::kw_only(), py::arg("R"),
             nc("k"), nc("omega"), nc("strain"), nc("wall_distance"), nc("mass_flux_i"),
             nc("mass_flux_j"), opt("inlet_k"), opt("inlet_omega"), opt("mu_wall"),
             opt("wall_omega"), py::arg("scheme") = "upwind1", py::arg("corrected") = true,
             py::arg("accelerated") = false)
        .def("line_implicit_delta", &op_delta, py::arg("field"), py::kw_only(), nc("rho"),
             nc("dt"), nc("diag"), nc("residual"), nc("mass_flux_i"), nc("mass_flux_j"),
             py::arg("sweeps") = 2, "Son residual()'ın Γ'larıyla Δk ya da Δω");
    m.def("positive_update", &positive_update, nc("phi"), nc("delta"), py::arg("theta") = 0.0);
    m.attr("OMEGA_STEP_FLOOR") = kOmegaStepFloor;
    m.def("strain_invariant", &strain_invariant, py::arg("uz_z"), py::arg("uz_r"),
          py::arg("ur_z"), py::arg("ur_r"), py::arg("hoop"));
}

void bind_sst(py::module_& root) {
    py::module_ m = root.def_submodule("sst", "Menter SST-2003m: kaynak terimleri ve 2B taşınım");
    const auto nc = [](const char* n) { return py::arg(n).noconvert(); };
    m.def("source", &source, nc("rho"), nc("k"), nc("omega"), nc("mu"), nc("strain"),
          nc("cross"), nc("wall_distance"));
    m.def("integrate", &integrate, nc("rho"), nc("k"), nc("omega"), nc("mu"), nc("strain"),
          nc("cross"), nc("wall_distance"), py::arg("dt"), py::arg("steps") = 1,
          "Yalnız kaynakla nokta örtük adımlar: (k, omega)");
    m.def("wall_omega", &sst_wall_omega, py::arg("nu"), py::arg("first_cell_distance"));
    m.def("constants", &constants);
    bind_transport(m);
}

}  // namespace

REGISTER_BINDINGS(bind_sst)
