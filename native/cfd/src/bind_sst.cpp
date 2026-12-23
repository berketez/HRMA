// bind_sst.cpp — SST-2003m kaynak terimlerinin Python bağlaması (sst.hpp).
// Diziler float64, C-bitişik, 1B ve aynı uzunlukta; tanım dışı girdi ValueError.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <string>

#include "fpe.hpp"
#include "gradients.hpp"
#include "registry.hpp"
#include "sst.hpp"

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

void bind_sst(py::module_& root) {
    py::module_ m = root.def_submodule("sst", "Menter SST-2003m kaynak terimleri");
    const auto nc = [](const char* n) { return py::arg(n).noconvert(); };
    m.def("source", &source, nc("rho"), nc("k"), nc("omega"), nc("mu"), nc("strain"),
          nc("cross"), nc("wall_distance"));
    m.def("integrate", &integrate, nc("rho"), nc("k"), nc("omega"), nc("mu"), nc("strain"),
          nc("cross"), nc("wall_distance"), py::arg("dt"), py::arg("steps") = 1,
          "Yalnız kaynakla nokta örtük adımlar: (k, omega)");
    m.def("wall_omega", &sst_wall_omega, py::arg("nu"), py::arg("first_cell_distance"));
    m.def("constants", &constants);
}

}  // namespace

REGISTER_BINDINGS(bind_sst)
