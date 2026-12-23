// bind_sa_neg.cpp — SA-neg türbülans çekirdeğinin Python bağlaması (V31
// VİSKOZ kulvarı). Yerleşim ve hata sözleşmesi: bind_viscous.cpp başlığı.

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
#include "sa_neg.hpp"
#include "transport.hpp"
#include "viscous_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::viscous;
using Array = py::array_t<double, py::array::c_style>;
using Optional = std::optional<Array>;

ConstField in(const Array& a, std::initializer_list<Index> shape, const char* name) {
    bool same = static_cast<std::size_t>(a.ndim()) == shape.size();
    py::ssize_t k = 0;
    std::string want = "(";
    for (const Index n : shape) {
        same = same && k < a.ndim() && static_cast<Index>(a.shape(k)) == n;
        want += std::to_string(n) + ",";
        ++k;
    }
    if (!same) {
        throw InvalidInput(std::string(name) + " biçimi " + want + ") olmalı");
    }
    return ConstField(a.data(), static_cast<Index>(a.size()));
}
ConstField in(const Optional& a, std::initializer_list<Index> shape, const char* name) {
    return a ? in(*a, shape, name) : ConstField{};
}
Array field2(Index a, Index b) {
    return Array({static_cast<py::ssize_t>(a), static_cast<py::ssize_t>(b)});
}
Array line(Index n) { return Array(static_cast<py::ssize_t>(n)); }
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

SweepControl sweep_control(std::optional<int> n, bool accelerated) {
    if (n && *n < 0) {
        throw InvalidInput("skew_iters negatif olamaz (0 = düzeltmesiz)");
    }
    return SweepControl{n ? *n : kAdaptiveSweeps, kSkewTol, accelerated};
}

py::tuple op_residual(SaNegOperator& op, const Array& U, const GasTransport& transport,
                      double R, const Array& nu_tilde, const Array& omega,
                      const Array& wall_distance, const Optional& mfi, const Optional& mfj,
                      const Optional& inlet, const std::string& scheme,
                      std::optional<int> skew_iters, bool corrected, bool density_term,
                      bool accelerated) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    SaInputs v;
    v.u = ConsView::from(in(U, {4, ni, nj}, "U").data(), g.cells());
    v.transport = transport;
    v.R = R;
    v.nu_tilde = in(nu_tilde, {ni, nj}, "nu_tilde");
    v.omega = in(omega, {ni, nj}, "omega");
    v.wall_distance = in(wall_distance, {ni, nj}, "wall_distance");
    v.mass_flux_i = in(mfi, {ni + 1, nj}, "mass_flux_i");
    v.mass_flux_j = in(mfj, {ni, nj + 1}, "mass_flux_j");
    v.inlet_nu_tilde = in(inlet, {nj}, "inlet_nu_tilde");
    v.scheme = parse_scheme(scheme);
    v.sweeps = sweep_control(skew_iters, accelerated);
    v.corrected = corrected;
    v.density_term = density_term;
    const char* names[] = {"convective",  "diffusive",  "production",
                           "destruction", "derivative", "mu_t"};
    Array res = field2(ni, nj);
    std::vector<Array> a;
    for (int k = 0; k < 6; ++k) {
        a.push_back(field2(ni, nj));
    }
    const SaViews view_{out(res),  out(a[0]), out(a[1]), out(a[2]),
                        out(a[3]), out(a[4]), out(a[5])};
    const SaSummary s = op.residual(v, view_);
    py::dict d;
    for (std::size_t k = 0; k < 6; ++k) {
        d[names[k]] = a[k];
    }
    Array diag = field2(ni, nj);
    Field dg = out(diag);
    for (Index c = 0; c < dg.size(); ++c) {
        const double t = view_.derivative[c];
        dg[c] = t < 0.0 ? -t : 0.0;
    }
    d["jacobian_diag"] = diag;
    d["negative_cell_count"] = s.negative_cells;
    d["axis_neumann_update"] = s.axis_neumann_update;
    d["mass_flux_source"] = mfi ? "caller" : "interpolated proxy";
    return py::make_tuple(res, d);
}

/// Taşınım tek başına (hacim integrali) — şema ve yön ölçümleri için.
Array op_convective(SaNegOperator& op, const Array& nu_tilde, const Array& mfi,
                    const Array& mfj, const Optional& i_lo, const Optional& i_hi,
                    const Optional& j_lo, const Optional& j_hi, const std::string& scheme) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    const FaceBoundary bc{in(i_lo, {nj}, "i_lo"), in(i_hi, {nj}, "i_hi"),
                          in(j_lo, {ni}, "j_lo"), in(j_hi, {ni}, "j_hi")};
    check_boundary(g, bc);
    const ConstField nt = in(nu_tilde, {ni, nj}, "nu_tilde");
    const ConstField a = in(mfi, {ni + 1, nj}, "mass_flux_i");
    const ConstField b = in(mfj, {ni, nj + 1}, "mass_flux_j");
    require_finite(nt, "nu_tilde");
    require_finite(a, "mass_flux_i");
    require_finite(b, "mass_flux_j");
    Array r = field2(ni, nj);
    SaWorkspace& ws = op.workspace();
    sa_convective(g, nt, a, b, bc, parse_scheme(scheme), view(ws.lo_r), view(ws.hi_r),
                  view(ws.jj.qs), out(r));
    return r;
}

/// Difüzyon bloğu tek başına (hacim integrali). ∇ν̃ verilen sınır
/// değerleriyle burada kurulur (Neumann ekseni YOK: çağıran verir).
Array op_diffusive(SaNegOperator& op, const Array& nu_tilde, const Array& rho, const Array& mu,
                   const Optional& i_lo, const Optional& i_hi, const Optional& j_lo,
                   const Optional& j_hi, std::optional<int> skew_iters, bool corrected,
                   bool density_term) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    const FaceBoundary bc{in(i_lo, {nj}, "i_lo"), in(i_hi, {nj}, "i_hi"),
                          in(j_lo, {ni}, "j_lo"), in(j_hi, {ni}, "j_hi")};
    check_boundary(g, bc);
    const ConstField nt = in(nu_tilde, {ni, nj}, "nu_tilde");
    const ConstField r = in(rho, {ni, nj}, "rho");
    const ConstField m = in(mu, {ni, nj}, "mu");
    require_finite(nt, "nu_tilde");
    require_positive(r, "rho");
    require_positive(m, "mu");
    const SweepControl sweeps = sweep_control(skew_iters, false);
    Array o = field2(ni, nj);
    const Field of = out(o);
    SaWorkspace& ws = op.workspace();
    const Status s = [&] {
        HRMA_FPE_SCOPE(guard, "sa_neg.diffusive");
        green_gauss_gradient(g, nt, bc, view(ws.nt_z), view(ws.nt_r), ws.grad, sweeps);
        const Status st = sa_diffusive(g, nt, r, m, bc, view(ws.nt_z), view(ws.nt_r), ws,
                                       sweeps, corrected, density_term, of);
        if (st.ok()) {
            guard.finish();
        }
        return st;
    }();
    throw_if_bad(s);
    return o;
}

py::tuple op_mass_flux(SaNegOperator& op, const Array& rho, const Array& uz, const Array& ur,
                       const Optional& inlet, const Optional& outlet, bool no_slip_wall,
                       bool accelerated) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    const ConstField r = in(rho, {ni, nj}, "rho");
    const ConstField a = in(uz, {ni, nj}, "uz");
    const ConstField b = in(ur, {ni, nj}, "ur");
    require_positive(r, "rho");
    require_finite(a, "uz");
    require_finite(b, "ur");
    MassFluxBoundary mb;
    mb.inlet = in(inlet, {4, nj}, "inlet_face_primitives");
    mb.outlet = in(outlet, {4, nj}, "outlet_face_primitives");
    mb.no_slip_wall = no_slip_wall;
    check_face_primitives(g, mb.inlet, "inlet_face_primitives");
    check_face_primitives(g, mb.outlet, "outlet_face_primitives");
    Array mi = field2(ni + 1, nj), mj = field2(ni, nj + 1);
    sa_face_mass_flux(g, r, a, b, mb, op.workspace(), sweep_control(std::nullopt, accelerated),
                      out(mi), out(mj));
    return py::make_tuple(mi, mj);
}

Array op_implicit(SaNegOperator& op, const Array& nu_tilde, const Array& rho, const Array& mu,
                  const Array& dt, const Array& diag, const Array& residual, const Array& mfi,
                  const Array& mfj) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    SaImplicitInputs v;
    v.nu_tilde = in(nu_tilde, {ni, nj}, "nu_tilde");
    v.rho = in(rho, {ni, nj}, "rho");
    v.mu = in(mu, {ni, nj}, "mu");
    v.dt = in(dt, {ni, nj}, "dt");
    v.jacobian_diag = in(diag, {ni, nj}, "jacobian_diag");
    v.residual = in(residual, {ni, nj}, "residual");
    v.mass_flux_i = in(mfi, {ni + 1, nj}, "mass_flux_i");
    v.mass_flux_j = in(mfj, {ni, nj + 1}, "mass_flux_j");
    Array d = field2(ni, nj);
    op.implicit_delta(v, out(d));
    return d;
}

/// Nokta dizilerinde kaynak ve türev (1B, aynı uzunluk).
py::dict free_source(const Array& rho, const Array& nu_tilde, const Array& mu,
                     const Array& omega, const Array& d) {
    const Index n = static_cast<Index>(rho.size());
    const ConstField r = in(rho, {n}, "rho"), t = in(nu_tilde, {n}, "nu_tilde"),
                     m = in(mu, {n}, "mu"), w = in(omega, {n}, "omega"), y = in(d, {n}, "d");
    require_positive(r, "rho");
    require_finite(t, "nu_tilde");
    require_positive(m, "mu");
    require_finite(w, "omega");
    require_positive(y, "d");
    for (Index k = 0; k < n; ++k) {
        if (w[k] < 0.0) {
            throw InvalidInput("omega negatif olamaz");
        }
    }
    Array p = line(n), q = line(n), s = line(n), j = line(n);
    const Field pp = out(p), qq = out(q), ss = out(s), jj = out(j);
    {
        HRMA_FPE_SCOPE(guard, "sa_neg.source");
        for (Index k = 0; k < n; ++k) {
            const SaSource x = sa_source(r[k], t[k], m[k], w[k], y[k]);
            pp[k] = x.production;
            qq[k] = x.destruction;
            ss[k] = x.derivative;
            jj[k] = x.derivative < 0.0 ? -x.derivative : 0.0;
        }
        guard.finish();
    }
    py::dict o;
    o["production"] = p;
    o["destruction"] = q;
    o["derivative"] = s;
    o["jacobian_diag"] = j;
    return o;
}

py::dict sa_constants() {
    py::dict d;
    d["c_b1"] = sa::cb1;
    d["sigma"] = sa::sigma;
    d["c_b2"] = sa::cb2;
    d["kappa"] = sa::kappa;
    d["c_w1"] = sa::cw1;
    d["c_w2"] = sa::cw2;
    d["c_w3"] = sa::cw3;
    d["c_v1"] = sa::cv1;
    d["c_v2"] = sa::cv2;
    d["c_v3"] = sa::cv3;
    d["c_t3"] = sa::ct3;
    d["c_n1"] = sa::cn1;
    d["r_lim"] = sa::r_lim;
    d["freestream_chi_band"] = py::make_tuple(sa::chi_free_lo, sa::chi_free_hi);
    return d;
}

template <class F>
auto checked(F f, bool nonnegative) {
    return [f, nonnegative](double x) {
        if (!finite_bits(x) || (nonnegative && x < 0.0)) {
            throw InvalidInput(nonnegative ? "χ ≥ 0 ve sonlu olmalı" : "χ sonlu olmalı");
        }
        return f(x);
    };
}

void bind_sa_neg(py::module_& m) {
    using namespace pybind11::literals;
    const auto nc = [](const char* n) { return py::arg(n).noconvert(); };
    const auto opt = [](const char* n) { return py::arg(n).noconvert() = py::none(); };
    py::class_<SaNegOperator>(m, "SaNegOperator",
                              "Izgara başına SA-neg operatörü (geometriyi ViscousOperator ile "
                              "paylaşır)")
        .def(py::init([](const ViscousOperator& v) {
                 return SaNegOperator(v.shared_geometry());
             }),
             "viscous_operator"_a)
        .def("residual", &op_residual, nc("U"), "transport"_a, py::kw_only(), "R"_a,
             nc("nu_tilde"), nc("omega"), nc("wall_distance"), opt("mass_flux_i"),
             opt("mass_flux_j"), opt("inlet_nu_tilde"), "scheme"_a = "upwind1",
             "skew_iters"_a = py::none(), "corrected"_a = true, "density_correction"_a = true,
             "accelerated"_a = false)
        .def("convective", &op_convective, nc("nu_tilde"), nc("mass_flux_i"),
             nc("mass_flux_j"), opt("i_lo"), opt("i_hi"), opt("j_lo"), opt("j_hi"),
             "scheme"_a = "upwind1")
        .def("diffusive", &op_diffusive, nc("nu_tilde"), nc("rho"), nc("mu"), opt("i_lo"),
             opt("i_hi"), opt("j_lo"), opt("j_hi"), "skew_iters"_a = py::none(),
             "corrected"_a = true, "density_correction"_a = true)
        .def("face_mass_flux", &op_mass_flux, nc("rho"), nc("uz"), nc("ur"),
             opt("inlet_face_primitives"), opt("outlet_face_primitives"),
             "no_slip_wall"_a = false, "accelerated"_a = false)
        .def("line_implicit_delta", &op_implicit, nc("nu_tilde"), nc("rho"), nc("mu"), nc("dt"),
             nc("jacobian_diag"), nc("residual"), nc("mass_flux_i"), nc("mass_flux_j"));

    m.def("sa_source", &free_source, nc("rho"), nc("nu_tilde"), nc("mu"), nc("omega"), nc("d"));
    m.def("sa_f_v1", checked(&sa_fv1, true), "chi"_a);
    m.def("sa_f_v2", checked(&sa_fv2, true), "chi"_a);
    m.def("sa_f_n", checked(&sa_fn, false), "chi"_a);
    m.def("sa_f_w",
          [](double r) {
              if (!finite_bits(r) || r < 0.0 || r > sa::r_lim) {
                  throw InvalidInput("r [0, r_lim] aralığında olmalı");
              }
              const Dual f = sa_fw(r);
              return py::make_tuple(f.v, f.d);
          },
          "r"_a, "(f_w, df_w/dr)");
    m.def("sa_modified_vorticity",
          [](double omega, double nu_tilde, double d, double nu) {
              if (!(omega >= 0.0) || !(nu_tilde >= 0.0) || !(d > 0.0) || !(nu > 0.0)) {
                  throw InvalidInput("omega ≥ 0, nu_tilde ≥ 0, d > 0, nu > 0 olmalı");
              }
              const Dual s = sa_modified_vorticity(omega, nu_tilde, d, nu);
              return py::make_tuple(s.v, s.d);
          },
          "omega"_a, "nu_tilde"_a, "d"_a, "nu"_a, "(S̃, dS̃/dν̃)");
    m.def("sa_freestream_nu_tilde", &sa_freestream_nu_tilde, "nu"_a, "ratio"_a);
    m.def("sa_point_implicit_delta", &sa_point_implicit_delta, "dt"_a, "residual"_a, "diag"_a);
    m.def("sa_constants", &sa_constants);
}

}  // namespace

REGISTER_BINDINGS(bind_sa_neg)
