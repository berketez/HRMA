// bind_chem.cpp — yanma kimyasının Python bağlaması (YANMA KİMYASI kulvarı).
//
// `Chemistry` nesnesi mekanizmayı (hrma/chemistry/reader.py'nin SI sözlüğü)
// alır; Thermo + Kinetics + Integrator + Equilibrium + Transport'u birlikte
// tutar (sınıf chem_integrator.hpp'dedir). Akış kulvarı bağlamasında
// `const hrma::native::chem::Chemistry&` parametresi bu Python nesnesini alır.
//
// Diziler float64, C-bitişik; hücre dizili girdi (n, ns). İstisna eşlemesi:
// ChemError → hrma_cfd_native.chem.ChemError (RuntimeError) ve alt sınıfları.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cmath>
#include <ctime>
#include <memory>
#include <string>
#include <vector>

#include "chem_equilibrium.hpp"
#include "chem_integrator.hpp"
#include "chem_kinetics.hpp"
#include "chem_mechanism.hpp"
#include "chem_thermo.hpp"
#include "chem_transport.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::chem;
using Array = py::array_t<double, py::array::c_style | py::array::forcecast>;

double number(const py::handle& d, const char* key) { return py::cast<double>(d[key]); }

std::vector<std::pair<int, double>> pairs(const py::handle& d, const char* key) {
    return py::cast<std::vector<std::pair<int, double>>>(d[key]);
}

Arrhenius arrhenius(const py::handle& d) {
    const auto v = py::cast<std::vector<double>>(d);
    if (v.size() != 3) {
        throw MechanismError("Arrhenius üçlüsü (A, b, Ta) olmalı");
    }
    return Arrhenius{v[0], v[1], v[2]};
}

std::unique_ptr<Chemistry> make(const py::dict& d) {
    MechanismData m;
    m.reference_pressure = number(d, "reference_pressure");
    m.elements = py::cast<std::vector<std::string>>(d["elements"]);
    m.element_weights = py::cast<std::vector<double>>(d["element_weights"]);
    if (m.elements.size() > static_cast<std::size_t>(kMaxElements)) {
        throw MechanismError("öğe sayısı üst sınırı aşıyor");
    }
    for (const py::handle s : py::cast<py::list>(d["species"])) {
        SpeciesData q;
        q.name = py::cast<std::string>(s["name"]);
        q.weight = number(s, "weight");
        const auto atoms = py::cast<std::vector<double>>(s["atoms"]);
        if (atoms.size() != m.elements.size()) {
            throw MechanismError("atom dizisi boyutu öğe sayısıyla uyuşmuyor: " + q.name);
        }
        for (std::size_t e = 0; e < atoms.size(); ++e) {
            q.atoms[e] = atoms[e];
        }
        const auto limits = py::cast<std::vector<double>>(s["limits"]);
        const auto coeff = py::cast<std::vector<std::vector<double>>>(s["coefficients"]);
        if (coeff.empty() || coeff.size() > static_cast<std::size_t>(kMaxRanges) ||
            limits.size() != coeff.size() + 1) {
            throw MechanismError("ısıl aralık/katsayı boyutu geçersiz: " + q.name);
        }
        q.thermo.ranges = static_cast<int>(coeff.size());
        for (std::size_t i = 0; i < limits.size(); ++i) {
            q.thermo.limits[i] = limits[i];
        }
        for (std::size_t r = 0; r < coeff.size(); ++r) {
            if (coeff[r].size() != 9) {
                throw MechanismError("ısıl çokterim 9 katsayılı olmalı: " + q.name);
            }
            for (std::size_t i = 0; i < 9; ++i) {
                q.thermo.coeff[r][i] = coeff[r][i];
            }
        }
        if (!s["transport"].is_none()) {
            const py::object t = s["transport"];
            q.transport.present = true;
            q.transport.geometry = py::cast<int>(t["geometry"]);
            q.transport.sigma = number(t, "sigma");
            q.transport.eps_k = number(t, "eps_k");
            q.transport.dipole = number(t, "dipole");
            q.transport.polarizability = number(t, "polarizability");
            q.transport.z_rot = number(t, "z_rot");
        }
        m.species.push_back(q);
    }
    for (const py::handle r : py::cast<py::list>(d["reactions"])) {
        ReactionData q;
        q.equation = py::cast<std::string>(r["equation"]);
        const int type = py::cast<int>(r["type"]);
        if (type < 0 || type > 2) {
            throw MechanismError("tepkime türü 0, 1 ya da 2 olmalı: " + q.equation);
        }
        q.type = static_cast<ReactionType>(type);
        q.reversible = py::cast<bool>(r["reversible"]);
        q.reactants = pairs(r, "reactants");
        q.products = pairs(r, "products");
        q.orders = pairs(r, "orders");
        q.efficiencies = pairs(r, "efficiencies");
        q.default_efficiency = number(r, "default_efficiency");
        q.rate = arrhenius(r["rate"]);
        if (!r["low"].is_none()) {
            q.low = arrhenius(r["low"]);
        }
        const auto troe = py::cast<std::vector<double>>(r["troe"]);
        if (troe.size() > 4) {
            throw MechanismError("Troe parametre sayısı en çok 4: " + q.equation);
        }
        q.troe = static_cast<int>(troe.size());
        for (std::size_t i = 0; i < troe.size(); ++i) {
            q.troe_parameters[i] = troe[i];
        }
        q.pressure_exponent = number(r, "pressure_exponent");
        q.pressure_reference = number(r, "pressure_reference");
        m.reactions.push_back(q);
    }
    return std::make_unique<Chemistry>(std::move(m));
}

void need(const Array& a, int ns, const char* name) {
    if (a.ndim() != 1 || a.shape(0) != ns) {
        throw CompositionError(std::string(name) + " biçimi (" + std::to_string(ns) + ",) olmalı");
    }
}

py::dict report(const AdvanceReport& r) {
    py::dict d;
    d["accepted"] = r.accepted;
    d["rejected"] = r.rejected;
    d["zeroed"] = r.zeroed;
    d["element_drift"] = r.element_drift;
    d["last_step"] = r.last_step;
    d["shortcut"] = r.shortcut;
    return d;
}

py::tuple advance(const Chemistry& c, double rho, double e, const Array& Y, double T, double dt,
                  double hint) {
    need(Y, c.num_species(), "Y");
    Array out(Y.shape(0));
    for (int s = 0; s < c.num_species(); ++s) {
        out.mutable_data()[s] = Y.data()[s];
    }
    const AdvanceReport r = c.advance_report(rho, e, out.mutable_data(), T, dt, hint);
    return py::make_tuple(T, out, report(r));
}

// Zaman kaydı: verilen anlarda T ve Y (tutuşma gecikmesi için).
py::tuple trajectory(const Chemistry& c, double rho, double e, const Array& Y0, double T,
                     const Array& times) {
    const int ns = c.num_species();
    need(Y0, ns, "Y");
    const py::ssize_t n = times.size();
    Array Ts(n), Ys({n, static_cast<py::ssize_t>(ns)});
    std::vector<double> y(Y0.data(), Y0.data() + ns);
    double t = 0.0, hint = 0.0;
    int steps = 0, rejected = 0;
    for (py::ssize_t i = 0; i < n; ++i) {
        const double next = times.data()[i];
        const AdvanceReport r = c.advance_report(rho, e, y.data(), T, next - t, hint);
        hint = r.last_step;
        steps += r.accepted;
        rejected += r.rejected;
        t = next;
        Ts.mutable_data()[i] = T;
        for (int s = 0; s < ns; ++s) {
            Ys.mutable_data()[i * ns + s] = y[static_cast<std::size_t>(s)];
        }
    }
    return py::make_tuple(Ts, Ys, steps, rejected);
}

// Sabit hacimde tutuşma gecikmesi: dT/dt'nin en büyük olduğu an. İntegratörün
// kendi adımları kullanılır; tepe, üç nokta paraboluyla yerleştirilir.
py::dict ignition_delay(const Chemistry& c, double rho, double e, const Array& Y0, double T,
                        double t_end, double max_fraction) {
    const int ns = c.num_species();
    need(Y0, ns, "Y");
    std::vector<double> y(Y0.data(), Y0.data() + ns), f(static_cast<std::size_t>(ns));
    KineticsWork w;
    const auto slope = [&](double& Tn) {
        if (!c.integrator.rates(rho, e, y.data(), Tn, w, f.data())) {
            throw ConvergenceError("tutuşma: hız hesaplanamadı");
        }
        double cv = 0.0, q = 0.0;
        for (int s = 0; s < ns; ++s) {
            const double R = c.thermo.species_gas_constant()[s];
            cv += y[static_cast<std::size_t>(s)] * R * (w.cp_R[s] - 1.0);
            q -= f[static_cast<std::size_t>(s)] * R * Tn * (w.h_RT[s] - 1.0);
        }
        return q / cv;
    };
    double t = 0.0, hint = 0.0;
    double ta = 0.0, tb = 0.0, tc = 0.0, sa = 0.0, sb = 0.0, sc = 0.0;
    double best = -1.0, t_best = 0.0;
    int steps = 0;
    sc = slope(T);
    const double T0 = T;
    while (t < t_end && steps < 400000) {
        // Adım: integratörün önerisi, ama gecikmenin max_fraction'ından büyük değil.
        // Taban 1e-10 s: t_end gecikmeden çok büyük verilse de tutuşma ilk adımda atlanmaz.
        double dt = hint > 0.0 ? hint : t_end;
        const double floor_time = t_end < 1.0e-6 ? 1.0e-4 * t_end : 1.0e-10;
        const double cap = max_fraction * (t > floor_time ? t : floor_time);
        dt = dt < cap ? dt : cap;
        dt = dt < t_end - t ? dt : t_end - t;
        const AdvanceReport r = c.advance_report(rho, e, y.data(), T, dt, hint);
        hint = r.last_step;
        steps += r.accepted;
        t += dt;
        ta = tb;
        sa = sb;
        tb = tc;
        sb = sc;
        tc = t;
        sc = slope(T);
        if (sb > sa && sb >= sc && sb > best && ta < tb) {
            const double d1 = (sb - sa) / (tb - ta), d2 = (sc - sb) / (tc - tb);
            const double curvature = (d2 - d1) / (tc - ta);
            best = sb;
            t_best = curvature < 0.0 ? 0.5 * (ta + tb) - 0.5 * d1 / curvature : tb;
        }
    }
    py::dict d;
    d["delay"] = t_best;
    d["max_dTdt"] = best;
    d["T_start"] = T0;
    d["T_end"] = T;
    d["Y_end"] = Array(ns, y.data());
    d["steps"] = steps;
    return d;
}

py::dict equilibrium(const Chemistry& c, const std::string& mode, double first, double second,
                     const Array& Y, double T_guess) {
    need(Y, c.num_species(), "Y");
    EquilibriumMode m;
    if (mode == "tp") {
        m = EquilibriumMode::tp;
    } else if (mode == "hp") {
        m = EquilibriumMode::hp;
    } else if (mode == "sp") {
        m = EquilibriumMode::sp;
    } else if (mode == "ev") {
        m = EquilibriumMode::ev;
    } else {
        throw CompositionError("denge kipi 'tp', 'hp', 'sp' ya da 'ev' olmalı; gelen '" + mode + "'");
    }
    std::vector<double> y0(Y.data(), Y.data() + Y.shape(0));
    c.thermo.sanitize_composition(y0.data());
    if (!std::isfinite(first) || !std::isfinite(second) || !std::isfinite(T_guess)) {
        throw CompositionError("denge girdisi sonlu değil");
    }
    Array out(Y.shape(0));
    const EquilibriumState s = [&] {
        HRMA_FPE_SCOPE(guard, "chem.equilibrium");
        const EquilibriumState r =
            c.equilibrium.solve(m, first, second, y0.data(), T_guess, out.mutable_data());
        guard.finish();
        return r;
    }();
    py::dict d;
    d["T"] = s.T;
    d["p"] = s.p;
    d["rho"] = s.rho;
    d["h"] = s.h;
    d["e"] = s.e;
    d["s"] = s.s;
    d["W"] = s.W;
    d["cp_eq"] = s.cp_eq;
    d["gamma_s"] = s.gamma_s;
    d["a"] = s.a;
    d["iterations"] = s.iterations;
    d["Y"] = out;
    return d;
}

// Hız ölçümü: `repeat` kez aynı hücre (bellek ayırma ve Python yükü döngü dışında).
// Süre işlemci zamanıdır (std::clock): paylaşılan makinede duvar saati yanıltır.
py::dict benchmark(const Chemistry& c, double rho, double e, const Array& Y, double T, double dt,
                   int repeat, double p) {
    const int ns = c.num_species();
    need(Y, ns, "Y");
    std::vector<double> y0(Y.data(), Y.data() + ns), y(y0), f(y0);
    const auto us = [&](std::clock_t a) {
        return 1.0e6 * static_cast<double>(std::clock() - a) / CLOCKS_PER_SEC / repeat;
    };
    double sink = 0.0;
    int accepted = 0;
    auto t0 = std::clock();
    for (int i = 0; i < repeat; ++i) {
        y = y0;
        double Tn = T;
        accepted = c.advance(rho, e, y.data(), Tn, dt);
        sink += Tn;
    }
    py::dict d;
    d["advance_us"] = us(t0);
    d["accepted"] = accepted;
    t0 = std::clock();
    for (int i = 0; i < repeat; ++i) {
        c.production_rates(rho, T + 1.0e-9 * i, y0.data(), f.data());
        sink += f[0];
    }
    d["rates_us"] = us(t0);
    t0 = std::clock();
    for (int i = 0; i < repeat; ++i) {
        sink += c.thermo.temperature_from_energy(e, y0.data(), T + 5.0);
    }
    d["temperature_us"] = us(t0);
    if (c.transport_model.available()) {
        double mu, lambda;
        t0 = std::clock();
        for (int i = 0; i < repeat; ++i) {
            c.transport(T, p, y0.data(), mu, lambda, f.data());
            sink += mu;
        }
        d["transport_us"] = us(t0);
    }
    {
        auto w = std::make_unique<KineticsWork>();
        for (int s = 0; s < ns; ++s) {
            w->C[s] = rho * y0[static_cast<std::size_t>(s)] * c.thermo.inv_weight()[s];
        }
        t0 = std::clock();
        for (int i = 0; i < repeat; ++i) {
            c.kinetics.evaluate<true>(T + 1.0e-9 * i, *w);
            sink += w->domega_dC[0];
        }
        d["jacobian_us"] = us(t0);
        std::vector<double> A(static_cast<std::size_t>(ns * ns));
        std::vector<int> pivot(static_cast<std::size_t>(ns));
        t0 = std::clock();
        for (int i = 0; i < repeat; ++i) {
            for (int k = 0; k < ns * ns; ++k) {
                A[static_cast<std::size_t>(k)] = -w->domega_dC[k];
            }
            for (int s = 0; s < ns; ++s) {
                A[static_cast<std::size_t>(s * ns + s)] += 1.0e9 + i;
            }
            lu_factor(A.data(), ns, ns, pivot.data());
            sink += A[0];
        }
        d["lu_us"] = us(t0);
    }
    d["sink"] = sink;
    return d;
}

// SOZLESME_YANMA.md uygunluğu: akış kulvarının göreceği şablon biçimi. Bütün
// `Gas` ve `Reaction` yöntemleri yalnız sözleşmedeki imzalarla çağrılır.
template <class Gas, class Reaction>
double contract_step(const Gas& gas, const Reaction& reaction, double rho, double p, double T,
                     double dt, double* Y, double* D, double* wdot) {
    const int ns = gas.num_species();
    const char* const first = gas.species_name(0);
    const double R = gas.gas_constant(Y);
    double e = gas.enthalpy(T, Y) - R * T;
    double sum = 0.0;
    for (int s = 0; s < ns; ++s) {
        sum += Y[s] * gas.enthalpy_species(s, T);
    }
    double mu = 0.0, lambda = 0.0;
    gas.transport(T, p, Y, mu, lambda, D);
    reaction.production_rates(rho, T, Y, wdot);
    const bool consistent = first[0] != '\0' && mu > 0.0 && lambda > 0.0 && gas.cp(T, Y) > R &&
                            std::fabs(sum - R * T - e) < 1e-9 * gas.cp(T, Y) * T;
    const int steps = reaction.advance(rho, e, Y, T, dt);
    const double back = gas.temperature_from_energy(e, Y, 0.9 * T);
    return consistent && steps > 0 ? back - T : 1.0e300;
}

void bind_chem(py::module_& m) {
    py::module_ sub = m.def_submodule("chem", "Yanma kimyası (NASA ısıl veri, Arrhenius, RODAS, denge)");
    static py::exception<ChemError> base(sub, "ChemError", PyExc_RuntimeError);
    static py::exception<MechanismError> mech(sub, "MechanismError", base.ptr());
    static py::exception<TemperatureRangeError> range(sub, "TemperatureRangeError", base.ptr());
    static py::exception<CompositionError> comp(sub, "CompositionError", base.ptr());
    static py::exception<ConvergenceError> conv(sub, "ConvergenceError", base.ptr());
    static py::exception<TransportDataError> trans(sub, "TransportDataError", base.ptr());
    py::register_exception_translator([](std::exception_ptr p) {
        try {
            if (p) {
                std::rethrow_exception(p);
            }
        } catch (const MechanismError& x) {
            py::set_error(mech, x.what());
        } catch (const TemperatureRangeError& x) {
            py::set_error(range, x.what());
        } catch (const CompositionError& x) {
            py::set_error(comp, x.what());
        } catch (const ConvergenceError& x) {
            py::set_error(conv, x.what());
        } catch (const TransportDataError& x) {
            py::set_error(trans, x.what());
        } catch (const ChemError& x) {
            py::set_error(base, x.what());
        }
    });
    sub.attr("MAX_SPECIES") = kMaxSpecies;
    sub.attr("MAX_REACTIONS") = kMaxReactions;

    py::class_<Chemistry>(sub, "Chemistry")
        .def(py::init(&make), py::arg("mechanism"))
        .def_property_readonly("num_species", &Chemistry::num_species)
        .def_property_readonly("num_reactions",
                               [](const Chemistry& c) { return c.kinetics.num_reactions(); })
        .def_property_readonly("t_min", [](const Chemistry& c) { return c.thermo.t_min(); })
        .def_property_readonly("t_max", [](const Chemistry& c) { return c.thermo.t_max(); })
        .def_property_readonly("transport_fit_error",
                               [](const Chemistry& c) { return c.transport_model.max_fit_error(); })
        .def_property(
            "rtol", [](const Chemistry& c) { return c.integrator.options.rtol; },
            [](Chemistry& c, double v) { c.integrator.options.rtol = v; })
        .def_property(
            "atol", [](const Chemistry& c) { return c.integrator.options.atol; },
            [](Chemistry& c, double v) { c.integrator.options.atol = v; })
        .def_property(
            "max_steps", [](const Chemistry& c) { return c.integrator.options.max_steps; },
            [](Chemistry& c, int v) { c.integrator.options.max_steps = v; })
        .def_property(
            "fixed_step", [](const Chemistry& c) { return c.integrator.options.fixed_step; },
            [](Chemistry& c, double v) { c.integrator.options.fixed_step = v; })
        .def_property(
            "cold_shortcut", [](const Chemistry& c) { return c.integrator.options.cold_shortcut; },
            [](Chemistry& c, bool v) { c.integrator.options.cold_shortcut = v; })
        .def("species_name",
             [](const Chemistry& c, int s) {
                 if (s < 0 || s >= c.num_species()) {
                     throw CompositionError("tür dizini aralık dışında: " + std::to_string(s));
                 }
                 return std::string(c.thermo.species_name(s));
             })
        .def("species_thermo",
             [](const Chemistry& c, double T) {
                 c.thermo.require_range(T);
                 const int ns = c.num_species();
                 double cp[kMaxSpecies], h[kMaxSpecies], s[kMaxSpecies];
                 c.thermo.cp_h_s(T, cp, h, s);
                 return py::make_tuple(Array(ns, cp), Array(ns, h), Array(ns, s));
             })
        .def("gas_constant",
             [](const Chemistry& c, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 return c.thermo.gas_constant(Y.data());
             })
        .def("cp",
             [](const Chemistry& c, double T, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 return c.thermo.cp(T, Y.data());
             })
        .def("enthalpy",
             [](const Chemistry& c, double T, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 return c.thermo.enthalpy(T, Y.data());
             })
        .def("enthalpy_species",
             [](const Chemistry& c, int s, double T) { return c.thermo.enthalpy_species(s, T); })
        .def("temperature_from_energy",
             [](const Chemistry& c, double e, const Array& Y, double T) {
                 need(Y, c.num_species(), "Y");
                 return c.thermo.temperature_from_energy(e, Y.data(), T);
             })
        .def("transport",
             [](const Chemistry& c, double T, double p, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 Array D(Y.shape(0));
                 double mu = 0.0, lambda = 0.0;
                 c.transport(T, p, Y.data(), mu, lambda, D.mutable_data());
                 return py::make_tuple(mu, lambda, D);
             })
        .def("production_rates",
             [](const Chemistry& c, double rho, double T, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 Array w(Y.shape(0));
                 c.production_rates(rho, T, Y.data(), w.mutable_data());
                 return w;
             })
        .def("rates_of_progress",
             [](const Chemistry& c, double T, const Array& C) {
                 need(C, c.num_species(), "C");
                 c.thermo.require_range(T);
                 KineticsWork w;
                 for (int s = 0; s < c.num_species(); ++s) {
                     w.C[s] = C.data()[s];
                 }
                 Array q({static_cast<py::ssize_t>(c.kinetics.num_reactions()),
                          static_cast<py::ssize_t>(3)});
                 if (!c.kinetics.evaluate<false>(T, w, q.mutable_data())) {
                     throw ConvergenceError("hız sabiti temsil edilemiyor (üstel taşma)");
                 }
                 return py::make_tuple(q, Array(c.num_species(), w.omega));
             })
        .def("jacobian",
             [](const Chemistry& c, double T, const Array& C) {
                 need(C, c.num_species(), "C");
                 c.thermo.require_range(T);
                 const int ns = c.num_species();
                 auto w = std::make_unique<KineticsWork>();
                 for (int s = 0; s < ns; ++s) {
                     w->C[s] = C.data()[s];
                 }
                 if (!c.kinetics.evaluate<true>(T, *w)) {
                     throw ConvergenceError("hız sabiti temsil edilemiyor (üstel taşma)");
                 }
                 return py::make_tuple(Array(ns, w->omega), Array({ns, ns}, w->domega_dC),
                                       Array(ns, w->domega_dT));
             })
        .def("advance", &advance, py::arg("rho"), py::arg("e"), py::arg("Y"), py::arg("T"),
             py::arg("dt"), py::arg("step_hint") = 0.0)
        .def("contract_step",
             [](const Chemistry& c, double rho, double p, double T, double dt, const Array& Y) {
                 need(Y, c.num_species(), "Y");
                 std::vector<double> y(Y.data(), Y.data() + Y.shape(0)), D(y), w(y);
                 return contract_step<Chemistry, Chemistry>(c, c, rho, p, T, dt, y.data(), D.data(),
                                                            w.data());
             })
        .def("trajectory", &trajectory, py::arg("rho"), py::arg("e"), py::arg("Y"), py::arg("T"),
             py::arg("times"))
        .def("ignition_delay", &ignition_delay, py::arg("rho"), py::arg("e"), py::arg("Y"),
             py::arg("T"), py::arg("t_end"), py::arg("max_fraction") = 0.01)
        .def("equilibrium", &equilibrium, py::arg("mode"), py::arg("first"), py::arg("second"),
             py::arg("Y"), py::arg("T_guess") = 0.0)
        .def("benchmark", &benchmark, py::arg("rho"), py::arg("e"), py::arg("Y"), py::arg("T"),
             py::arg("dt"), py::arg("repeat"), py::arg("p"));
}

}  // namespace

REGISTER_BINDINGS(bind_chem)
