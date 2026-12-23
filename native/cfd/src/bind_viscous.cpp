// bind_viscous.cpp — gradyan, viskoz kalıntı, taşınım, duvar mesafesi ve duvar
// çıktılarının Python bağlaması (V31 VİSKOZ kulvarı).
//
// Yerleşim (SOZLESME.md): U ve dudt (4, ni, nj); skaler alan (ni, nj);
// gradyan (ni, nj, 2) = [∂/∂z, ∂/∂r]; sınır yüzü primitifleri (4, nj) =
// [ρ, u_z, u_r, p]; ızgara dizileri AxisymGrid alanlarının kendisi. Diziler
// float64 ve C-bitişik olmalıdır; tür/sıra dönüşümü SESSİZCE yapılmaz
// (noconvert → TypeError).
//
// Hatalar: bozuk girdi ValueError; fiziksel olmayan durum
// ViscousNonphysicalStateError (ArithmeticError); beklenmeyen NaN/taşma
// FloatingPointError.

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
#include "transport.hpp"
#include "viscous_flux.hpp"
#include "wall_distance.hpp"
#include "wall_output.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::viscous;
using Array = py::array_t<double, py::array::c_style>;
using Optional = std::optional<Array>;

ConstField in(const Array& a, std::initializer_list<Index> shape, const char* name) {
    bool same = static_cast<std::size_t>(a.ndim()) == shape.size();
    std::string want = "(", got = "(";
    py::ssize_t k = 0;
    for (const Index n : shape) {
        same = same && k < a.ndim() && static_cast<Index>(a.shape(k)) == n;
        want += std::to_string(n) + ",";
        ++k;
    }
    for (py::ssize_t d = 0; d < a.ndim(); ++d) {
        got += std::to_string(a.shape(d)) + ",";
    }
    if (!same) {
        throw InvalidInput(std::string(name) + " biçimi " + want + ") olmalı, gelen " + got +
                           ")");
    }
    return ConstField(a.data(), static_cast<Index>(a.size()));
}
ConstField in(const Optional& a, std::initializer_list<Index> shape, const char* name) {
    return a ? in(*a, shape, name) : ConstField{};
}
Array zeros(std::initializer_list<Index> shape) {
    std::vector<py::ssize_t> s;
    for (const Index n : shape) {
        s.push_back(static_cast<py::ssize_t>(n));
    }
    Array a(s);
    double* p = a.mutable_data();
    for (py::ssize_t k = 0; k < a.size(); ++k) {
        p[k] = 0.0;
    }
    return a;
}
Field out(Array& a) { return Field(a.mutable_data(), static_cast<Index>(a.size())); }

/// İki bileşen dizisini (..., 2) biçiminde birleştirir.
Array pack2(ConstField z, ConstField r, Index a, Index b) {
    Array g = zeros({a, b, 2});
    Field o = out(g);
    for (Index k = 0; k < a * b; ++k) {
        o[2 * k] = z[k];
        o[2 * k + 1] = r[k];
    }
    return g;
}
void unpack2(ConstField g, std::vector<double>& z, std::vector<double>& r) {
    z.resize(g.size() / 2);
    r.resize(g.size() / 2);
    for (Index k = 0; k < z.size(); ++k) {
        z[k] = g[2 * k];
        r[k] = g[2 * k + 1];
    }
}

WallThermal parse_wall(const std::string& s) {
    if (s == "isothermal") {
        return WallThermal::isothermal;
    }
    if (s == "adiabatic") {
        return WallThermal::adiabatic;
    }
    throw InvalidInput("wall_thermal 'isothermal' ya da 'adiabatic' olmalı (varsayılan yok); "
                       "gelen '" + s + "'");
}

ViscousOperator make_operator(const Array& Z, const Array& R, const Array& volume,
                              const Array& area_planar, const Array& face_i,
                              const Array& face_j, const Array& z_centers,
                              const Array& r_centers) {
    if (volume.ndim() != 2 || volume.shape(0) < 1 || volume.shape(1) < 2) {
        throw InvalidInput("volume (ni ≥ 1, nj ≥ 2) biçiminde 2B dizi olmalı");
    }
    const Index ni = static_cast<Index>(volume.shape(0));
    const Index nj = static_cast<Index>(volume.shape(1));
    GridPointers g;
    g.ni = ni;
    g.nj = nj;
    g.Z = in(Z, {ni + 1, nj + 1}, "Z").data();
    g.R = in(R, {ni + 1, nj + 1}, "R").data();
    g.volume = volume.data();
    g.area_planar = in(area_planar, {ni, nj}, "area_planar").data();
    g.face_i = in(face_i, {ni + 1, nj, 2}, "face_i").data();
    g.face_j = in(face_j, {ni, nj + 1, 2}, "face_j").data();
    g.z_centers = in(z_centers, {ni, nj}, "z_centers").data();
    g.r_centers = in(r_centers, {ni, nj}, "r_centers").data();
    return ViscousOperator(g);
}

FaceBoundary boundary(const Geometry& g, const Optional& i_lo, const Optional& i_hi,
                      const Optional& j_lo, const Optional& j_hi) {
    FaceBoundary bc{in(i_lo, {g.nj()}, "i_lo"), in(i_hi, {g.nj()}, "i_hi"),
                    in(j_lo, {g.ni()}, "j_lo"), in(j_hi, {g.ni()}, "j_hi")};
    check_boundary(g, bc);
    return bc;
}

ConstField scalar(const Geometry& g, const Array& phi, const char* name) {
    const ConstField p = in(phi, {g.ni(), g.nj()}, name);
    require_finite(p, name);
    return p;
}

SweepControl sweep_control(std::optional<int> n, double tol, bool accelerated) {
    if (n && *n < 0) {
        throw InvalidInput("skew_iters negatif olamaz (0 = düzeltmesiz)");
    }
    if (!finite_bits(tol) || !(tol > 0.0)) {
        throw InvalidInput("tol pozitif ve sonlu olmalı");
    }
    return SweepControl{n ? *n : kAdaptiveSweeps, tol, accelerated};
}

py::tuple op_gradient(ViscousOperator& op, const Array& phi, const Optional& i_lo,
                      const Optional& i_hi, const Optional& j_lo, const Optional& j_hi,
                      std::optional<int> skew_iters, double tol, bool accelerated) {
    const Geometry& g = op.geometry();
    const ConstField p = scalar(g, phi, "phi");
    const FaceBoundary bc = boundary(g, i_lo, i_hi, j_lo, j_hi);
    std::vector<double> z(g.cells()), r(g.cells());
    const SweepControl ctl = sweep_control(skew_iters, tol, accelerated);
    const GradientInfo info = [&] {
        HRMA_FPE_SCOPE(guard, "viscous.gradient");
        const GradientInfo i =
            green_gauss_gradient(g, p, bc, view(z), view(r), op.workspace().grad, ctl);
        guard.finish();
        return i;
    }();
    py::dict d;
    d["skew_iters_used"] = info.sweeps;
    d["last_update_rel"] = info.last_update_rel;
    d["converged"] = info.converged;
    return py::make_tuple(pack2(view(z), view(r), g.ni(), g.nj()), d);
}

py::tuple op_faces(ViscousOperator& op, const Array& phi, const Array& grad,
                   const Optional& i_lo, const Optional& i_hi, const Optional& j_lo,
                   const Optional& j_hi, bool corrected) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    const ConstField p = scalar(g, phi, "phi");
    const ConstField gg = in(grad, {ni, nj, 2}, "grad");
    require_finite(gg, "grad");
    const FaceBoundary bc = boundary(g, i_lo, i_hi, j_lo, j_hi);
    std::vector<double> z, r;
    unpack2(gg, z, r);
    Array vi = zeros({ni + 1, nj}), vj = zeros({ni, nj + 1});
    std::vector<double> iz((ni + 1) * nj), ir(iz), jz(ni * (nj + 1)), jr(jz);
    Field oi = out(vi), oj = out(vj);
    {
        HRMA_FPE_SCOPE(guard, "viscous.faces");
        for (Index k = 0; k <= ni; ++k) {
            const Field row = oi.subspan(k * nj, nj);
            face_values_i(g, p, view(z), view(r), bc, k, row);
            face_gradient_i(g, p, view(z), view(r), ConstField(row.data(), nj), k, corrected,
                            view(iz).subspan(k * nj, nj), view(ir).subspan(k * nj, nj));
        }
        for (Index i = 0; i < ni; ++i) {
            const Index s = i * (nj + 1);
            const Field row = oj.subspan(s, nj + 1);
            face_values_j(g, p, view(z), view(r), bc, i, row);
            face_gradient_j(g, p, view(z), view(r), ConstField(row.data(), nj + 1), i,
                            corrected, view(jz).subspan(s, nj + 1),
                            view(jr).subspan(s, nj + 1));
        }
        guard.finish();
    }
    return py::make_tuple(vi, vj, pack2(view(iz), view(ir), ni + 1, nj),
                          pack2(view(jz), view(jr), ni, nj + 1));
}

py::tuple op_residual(ViscousOperator& op, const Array& U, const GasTransport& transport,
                      double R, const std::string& wall_thermal, const Optional& T_wall,
                      const Optional& mu_t, const Optional& inlet, const Optional& outlet,
                      std::optional<int> skew_iters, bool corrected, bool accelerated,
                      int boundary_order) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj(), n = g.cells();
    ViscousInputs v;
    v.u = ConsView::from(in(U, {4, ni, nj}, "U").data(), n);
    v.transport = transport;
    v.R = R;
    v.wall = parse_wall(wall_thermal);
    v.T_wall = in(T_wall, {ni}, "T_wall");
    v.mu_t = in(mu_t, {ni, nj}, "mu_t");
    v.inlet = in(inlet, {4, nj}, "inlet_face_primitives");
    v.outlet = in(outlet, {4, nj}, "outlet_face_primitives");
    v.sweeps = sweep_control(skew_iters, kSkewTol, accelerated);
    v.corrected = corrected;
    v.wall_order = boundary_order;
    Array dudt = zeros({4, ni, nj});
    const char* names[] = {"tau_wall_Pa",  "traction_z_Pa", "traction_r_Pa", "q_wall_W_m2",
                           "T_wall_K",     "T_cell_K",      "mu_wall_Pa_s",  "k_wall_W_mK"};
    std::vector<Array> w;
    for (int k = 0; k < 8; ++k) {
        w.push_back(zeros({ni}));
    }
    const WallViews wv{out(w[0]), out(w[1]), out(w[2]), out(w[3]),
                       out(w[4]), out(w[5]), out(w[6]), out(w[7])};
    const ViscousSummary s = op.residual(v, out(dudt), wv);
    py::dict d;
    for (int k = 0; k < 8; ++k) {
        d[names[k]] = w[static_cast<std::size_t>(k)];
    }
    const VelocityGradients vel = op.velocity_gradients();
    const auto c = [](Field f) { return ConstField(f.data(), f.size()); };
    d["grad_uz"] = pack2(c(vel.uz_z), c(vel.uz_r), ni, nj);
    d["grad_ur"] = pack2(c(vel.ur_z), c(vel.ur_r), ni, nj);
    Array omega = zeros({ni, nj});
    vorticity_magnitude(vel, out(omega));
    d["omega"] = omega;
    d["neumann_face_update_K"] = s.neumann_update_T;
    d["wall_heat_W"] = s.wall_heat_W;
    d["axial_friction_force_on_fluid_N"] = s.axial_friction_on_fluid_N;
    d["inlet_energy_flux_W"] = s.inlet_energy_W;
    d["outlet_energy_flux_W"] = s.outlet_energy_W;
    d["inlet_axial_force_N"] = s.inlet_axial_N;
    d["outlet_axial_force_N"] = s.outlet_axial_N;
    if (mu_t) {
        d["mu_t_over_mu_max"] = s.mu_t_over_mu_max;
    } else {
        d["mu_t_over_mu_max"] = py::none();  // laminer koşuda oran uydurulmaz
    }
    return py::make_tuple(dudt, d);
}

Array op_spectral_radius(ViscousOperator& op, const Array& U, const GasTransport& transport,
                         double R, const Optional& mu_t, bool as_time_step) {
    const Geometry& g = op.geometry();
    transport.validate();
    transport.check_gas_constant(R);
    const ConstField m = in(mu_t, {g.ni(), g.nj()}, "mu_t");
    require_finite(m, "mu_t");
    for (Index c = 0; c < m.size(); ++c) {
        if (m[c] < 0.0) {
            throw InvalidInput("mu_t negatif olamaz");
        }
    }
    const ConsView u = ConsView::from(in(U, {4, g.ni(), g.nj()}, "U").data(), g.cells());
    Array lam = zeros({g.ni(), g.nj()});
    Field o = out(lam);
    const Status s = [&] {
        HRMA_FPE_SCOPE(guard, "viscous.spectral_radius");
        const Status st = viscous_spectral_radius(g, u, transport, R, m, op.workspace(), o);
        if (st.ok()) {
            if (as_time_step) {
                for (Index c = 0; c < o.size(); ++c) {
                    o[c] = g.volume[c] / o[c];
                }
            }
            guard.finish();
        }
        return st;
    }();
    throw_if_bad(s);
    return lam;
}

Array op_wall_distance(ViscousOperator& op, const Optional& poly_z, const Optional& poly_r,
                       const Array& Z, const Array& R) {
    const Geometry& g = op.geometry();
    const Index ni = g.ni(), nj = g.nj();
    if (poly_z.has_value() != poly_r.has_value()) {
        throw InvalidInput("poly_z ve poly_r birlikte verilir");
    }
    std::vector<double> pz, pr;
    if (poly_z) {
        const ConstField a = in(*poly_z, {static_cast<Index>(poly_z->size())}, "poly_z");
        const ConstField b = in(*poly_r, {a.size()}, "poly_r");
        pz.assign(a.data(), a.data() + a.size());
        pr.assign(b.data(), b.data() + b.size());
    } else {  // ızgaranın kendi duvar köşe çizgisi
        const ConstField a = in(Z, {ni + 1, nj + 1}, "Z");
        const ConstField b = in(R, {ni + 1, nj + 1}, "R");
        for (Index i = 0; i <= ni; ++i) {
            pz.push_back(a[i * (nj + 1) + nj]);
            pr.push_back(b[i * (nj + 1) + nj]);
        }
    }
    Array d = zeros({ni, nj});
    point_polyline_distance(view(g.z_centers()), view(g.r_centers()),
                            ConstField(pz.data(), pz.size()), ConstField(pr.data(), pr.size()),
                            out(d));
    return d;
}

Array free_distance(const Array& pz, const Array& pr, const Array& poly_z,
                    const Array& poly_r) {
    const Index n = static_cast<Index>(pz.size()), m = static_cast<Index>(poly_z.size());
    Array d = zeros({n});
    point_polyline_distance(in(pz, {n}, "pz"), in(pr, {n}, "pr"), in(poly_z, {m}, "poly_z"),
                            in(poly_r, {m}, "poly_r"), out(d));
    return d;
}

py::tuple free_stress(double duz_dz, double duz_dr, double dur_dz, double dur_dr,
                      double ur_over_r, double mu) {
    const Stress s = stress_axisym(duz_dz, duz_dr, dur_dz, dur_dr, ur_over_r, mu);
    return py::make_tuple(s.zz, s.rr, s.zr, s.tt, s.theta);
}

Array op_y_plus(ViscousOperator& op, const Array& p_cell, const Array& T_wall,
                const Array& tau_wall, const Array& mu_wall, double R) {
    const Index ni = op.geometry().ni();
    Array y = zeros({ni});
    wall_y_plus(op.geometry(), in(p_cell, {ni}, "p_cell"), in(T_wall, {ni}, "T_wall"),
                in(tau_wall, {ni}, "tau_wall"), in(mu_wall, {ni}, "mu_wall"), R, out(y));
    return y;
}

Array free_h_g(const Array& q, const Array& T_aw, const Array& T_wall) {
    const Index n = static_cast<Index>(q.size());
    Array h = zeros({n});
    heat_transfer_coefficient(in(q, {n}, "q_wall"), in(T_aw, {n}, "T_aw"),
                              in(T_wall, {n}, "T_wall"), out(h));
    return h;
}

py::dict op_friction(ViscousOperator& op, const Array& tau, const Array& traction_z,
                     const Array& exit_prim) {
    const Geometry& g = op.geometry();
    const FrictionLoss f = friction_thrust_loss(g, in(tau, {g.ni()}, "tau_wall"),
                                                in(traction_z, {g.ni()}, "traction_z"),
                                                in(exit_prim, {4, g.nj()}, "exit_prim"));
    py::dict d;
    d["friction_force_N"] = f.traction_N;
    d["friction_force_tangential_N"] = f.tangential_N;
    d["momentum_thrust_N"] = f.momentum_thrust_N;
    d["exit_pressure_force_N"] = f.exit_pressure_force_N;
    d["exit_mass_flow_kg_s"] = f.exit_mass_flow_kg_s;
    d["friction_loss_fraction"] = f.loss_fraction;
    return d;
}

py::dict viscous_constants() {
    py::dict d;
    d["stokes_bulk"] = kStokesBulk;
    d["prandtl_turbulent"] = kPrandtlTurbulent;
    d["gas_consistency_tol"] = kGasConsistencyTol;
    d["skew_tol"] = kSkewTol;
    d["max_skew_sweeps"] = kMaxSkewSweeps;
    d["neumann_max_passes"] = kNeumannMaxPasses;
    d["noise_factor"] = kNoiseFactor;
    d["recovery_exponent_laminar"] = kRecoveryLaminar;
    d["recovery_exponent_turbulent"] = kRecoveryTurbulent;
    return d;
}

py::dict wall_geometry(const ViscousOperator& op) {
    const Geometry& g = op.geometry();
    const auto a = [&](const std::vector<double>& v) {
        Array x = zeros({g.ni()});
        Field o = out(x);
        for (Index i = 0; i < g.ni(); ++i) {
            o[i] = v[i];
        }
        return x;
    };
    py::dict d;
    d["z_m"] = a(g.wall_z);
    d["r_m"] = a(g.wall_r);
    d["area_m2"] = a(g.wall_area);
    d["n_z"] = a(g.wall_nz);
    d["n_r"] = a(g.wall_nr);
    d["first_cell_distance_m"] = a(g.wall_dist);
    return d;
}

void bind_viscous(py::module_& m) {
    using namespace pybind11::literals;
    py::register_exception<NonphysicalState>(m, "ViscousNonphysicalStateError",
                                             PyExc_ArithmeticError);
    py::class_<GasTransport>(m, "GasTransport",
                             "Çözülmüş taşınım durumu (gas_transport.GasTransport'un sayıları)")
        .def(py::init([](double gamma, double T_ref, double mu_ref, double cp, double prandtl,
                         double prandtl_turbulent, double viscosity_exponent) {
                 const GasTransport t{gamma,   T_ref,             mu_ref,            cp,
                                      prandtl, prandtl_turbulent, viscosity_exponent};
                 t.validate();
                 return t;
             }),
             py::kw_only(), "gamma"_a, "T_ref"_a, "mu_ref"_a, "cp"_a, "prandtl"_a,
             "prandtl_turbulent"_a, "viscosity_exponent"_a)
        .def("viscosity",
             [](const GasTransport& t, double T) {
                 if (!finite_bits(T) || !(T > 0.0)) {
                     throw InvalidInput("sıcaklık pozitif ve sonlu olmalı");
                 }
                 return t.viscosity(T);
             },
             "T"_a)
        .def("conductivity",
             [](const GasTransport& t, double mu, double mu_t) {
                 if (!finite_bits(mu) || !(mu > 0.0) || !finite_bits(mu_t) || mu_t < 0.0) {
                     throw InvalidInput("mu > 0 ve mu_t ≥ 0 olmalı");
                 }
                 return t.conductivity(mu, mu_t);
             },
             "mu"_a, "mu_t"_a = 0.0);

    const auto nc = [](const char* n) { return py::arg(n).noconvert(); };
    const auto opt = [](const char* n) { return py::arg(n).noconvert() = py::none(); };
    py::class_<ViscousOperator>(m, "ViscousOperator",
                                "Izgara başına viskoz operatör (geometri + ön bellek)")
        .def(py::init(&make_operator), nc("Z"), nc("R"), nc("volume"), nc("area_planar"),
             nc("face_i"), nc("face_j"), nc("z_centers"), nc("r_centers"))
        .def("gradient", &op_gradient, nc("phi"), opt("i_lo"), opt("i_hi"), opt("j_lo"),
             opt("j_hi"), "skew_iters"_a = py::none(), "tol"_a = kSkewTol,
             "accelerated"_a = false)
        .def("face_values_and_gradients", &op_faces, nc("phi"), nc("grad"), opt("i_lo"),
             opt("i_hi"), opt("j_lo"), opt("j_hi"), "corrected"_a = true)
        .def("residual", &op_residual, nc("U"), "transport"_a, py::kw_only(), "R"_a,
             "wall_thermal"_a, opt("T_wall"), opt("mu_t"), opt("inlet_face_primitives"),
             opt("outlet_face_primitives"), "skew_iters"_a = py::none(), "corrected"_a = true,
             "accelerated"_a = false, "boundary_order"_a = 1)
        .def("spectral_radius",
             [](ViscousOperator& op, const Array& U, const GasTransport& t, double R,
                const Optional& mu_t) { return op_spectral_radius(op, U, t, R, mu_t, false); },
             nc("U"), "transport"_a, py::kw_only(), "R"_a, opt("mu_t"))
        .def("local_dt_limit",
             [](ViscousOperator& op, const Array& U, const GasTransport& t, double R,
                const Optional& mu_t) { return op_spectral_radius(op, U, t, R, mu_t, true); },
             nc("U"), "transport"_a, py::kw_only(), "R"_a, opt("mu_t"))
        .def("wall_distance",
             [](ViscousOperator& op, const Array& Z, const Array& R) {
                 return op_wall_distance(op, std::nullopt, std::nullopt, Z, R);
             },
             nc("Z"), nc("R"), "Izgaranın kendi duvar çizgisine mesafe")
        .def("wall_distance_to",
             [](ViscousOperator& op, const Array& pz, const Array& pr) {
                 return op_wall_distance(op, pz, pr, pz, pr);
             },
             nc("poly_z"), nc("poly_r"), "Verilen (gerçek kontur) poliçizgiye mesafe")
        .def("wall_geometry", &wall_geometry)
        .def("y_plus", &op_y_plus, nc("p_cell"), nc("T_wall"), nc("tau_wall"), nc("mu_wall"),
             "R"_a)
        .def("friction_thrust_loss", &op_friction, nc("tau_wall"), nc("traction_z"),
             nc("exit_prim"));

    m.def("stress_axisym", &free_stress, "duz_dz"_a, "duz_dr"_a, "dur_dz"_a, "dur_dr"_a,
          "ur_over_r"_a, "mu"_a, "(τ_zz, τ_rr, τ_zr, τ_θθ, Θ)");
    m.def("point_polyline_distance", &free_distance, nc("pz"), nc("pr"), nc("poly_z"),
          nc("poly_r"));
    m.def("recovery_factor", &recovery_factor, "prandtl"_a, "turbulent"_a);
    m.def("recovery_temperature", &recovery_temperature, "T_edge"_a, "mach"_a, "gamma"_a,
          "recovery"_a);
    m.def("heat_transfer_coefficient", &free_h_g, nc("q_wall"), nc("T_aw"), nc("T_wall"));
    m.def("viscous_constants", &viscous_constants);
}

}  // namespace

REGISTER_BINDINGS(bind_viscous)
