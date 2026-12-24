// rx_transport_turb.hpp — taşınan türbülans modeli (Spalart–Allmaras) yanmalı
// akışın kararlı kipinde.
//
// Kapanış işlevleri, sabitler ve kaynağın tam türevi sa_neg.hpp'dendir (ICCFD7-1902:
// SA-noft2 + negatif dal; birincil kaynak ve sınamaları orada). Burada yalnız
// yanmalı çekirdeğin ağında taşınım vardır:
//   ρ Dν̃/Dτ = ρ(P − D) + (1/σ)∇·(Γ∇ν̃) + (c_b2/σ)ρ|∇ν̃|² − (1/σ)(ν + ν̃f_n)∇ρ·∇ν̃
// (Denk. 9'un sürekliliği çıkarılmış hâli; Γ = μ + ρν̃f_n). Taşınım yanmalı
// çözücünün KENDİ yüz kütle akılarıyla ve birinci mertebe üst akımladır (SA'nın
// alışılmış seçimi); iki denklem aynı sürekliliği görür.
//
// Çözüm: radyal satır örtük üç köşegen, eksende Gauss–Seidel (ileri + geri).
// Matris köşegen baskındır: taşınım üst akımlı, difüzyon simetrik, kaynağın yalnız
// sönümleyici türevi köşegende. Duvarda ν̃ = 0; üfleyen duvardan gelen gaz ν̃ = 0
// taşır; girişte ν̃ verilir; eksen ve çıkışta sıfır gradyan.
//
// SINIRLAR: tepkime hızları ortalama sıcaklıkla; Pr_t ve Sc_t sabit; sıkışabilirlik
// ve dönme düzeltmesi yok.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <vector>

#include "fpe.hpp"
#include "rx_residual.hpp"
#include "sa_neg.hpp"
#include "wall_distance.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

template <class Gas>
class SaTransport {
public:
    SaTransport(RxCore<Gas>& core, double inlet_ratio)
        : core_(core), ni_(core.ni()), nj_(core.nj()), ratio_(inlet_ratio) {
        const std::size_t cells = ni_ * nj_;
        nt_.assign(cells, 0.0);
        delta_.assign(cells, 0.0);
        mu_.assign(cells, 0.0);
        distance_.assign(cells, 0.0);
        for (auto* v : {&west_, &east_, &south_, &north_, &diag_, &right_}) v->assign(cells, 0.0);
        std::vector<double> wz, wr;
        for (std::size_t i = 0; i < ni_; ++i) {       // duvar yüzlerinin uçları
            const auto& f = core_.faces_j_[i * (nj_ + 1) + nj_];
            // Yüz ortası ve doğrultusu: t = (n_r, −n_z); yarı boy alan/(2πr) ya da alan.
            const double half = 0.5 * (core_.axisymmetric_ ? f.area / (kTwoPi * f.rc) : f.area);
            if (i == 0) {
                wz.push_back(f.zc - half * f.nr);
                wr.push_back(f.rc + half * f.nz);
            }
            wz.push_back(f.zc + half * f.nr);
            wr.push_back(f.rc - half * f.nz);
        }
        viscous::point_polyline_distance(
            viscous::ConstField(core_.zc_.data(), cells), viscous::ConstField(core_.rc_.data(), cells),
            viscous::ConstField(wz.data(), wz.size()), viscous::ConstField(wr.data(), wr.size()),
            viscous::Field(distance_.data(), cells));
    }

    std::vector<double>& nu_tilde() noexcept { return nt_; }

    // Verilmemiş alan: girişteki orana göre düzgün ν̃ = oran · ν.
    void fill_default() {
        viscosity();
        for (std::size_t c = 0; c < nt_.size(); ++c) {
            nt_[c] = ratio_ * mu_[c] / core_.cell(c / nj_, c % nj_).rho;
        }
    }

    // Son kalıntının akı ve gradyanlarıyla bir satır örtük adım; μ_t yenilenir.
    // Dönüş: ‖Δν̃‖/‖ν̃‖ (hücre ortalaması; yakınsama göstergesi).
    double step(double cfl) {
        viscosity();
        core_.workers_.run(ni_, [&](std::size_t from, std::size_t to, int) {
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < nj_; ++j) assemble(i, j, cfl);
            }
        });
        std::fill(delta_.begin(), delta_.end(), 0.0);
        std::vector<double> gamma(nj_);
        for (int sweep = 0; sweep < 2; ++sweep) {
            for (std::size_t k = 0; k < ni_; ++k) line(sweep == 0 ? k : ni_ - 1 - k, gamma);
        }
        double change = 0.0, size = 0.0;
        for (std::size_t c = 0; c < nt_.size(); ++c) {
            // Pozitif dalda kalınır: adım başına en çok %90 azalma (yalnız yolu etkiler).
            const double next = std::max(nt_[c] + delta_[c], 0.1 * nt_[c]);
            change += (next - nt_[c]) * (next - nt_[c]);
            size += next * next;
            nt_[c] = next;
        }
        publish();
        return size > 0.0 ? std::sqrt(change / size) : 0.0;
    }

    void publish() {
        for (std::size_t c = 0; c < nt_.size(); ++c) {
            core_.mu_t_[c] = viscous::sa_eddy_viscosity(core_.cell(c / nj_, c % nj_).rho, nt_[c], mu_[c]);
        }
    }
    void viscosity() {
        core_.workers_.each(nt_.size(), [&](std::size_t c) {
            const CellPrim& w = core_.cell(c / nj_, c % nj_);
            double lam = 0.0;
            double D[kMaxSpecies];
            core_.gas_->transport(w.T, w.p, core_.cell_y(c / nj_, c % nj_), mu_[c], lam, D);
        });
    }

private:
    void assemble(std::size_t i, std::size_t j, double cfl) {
        const std::size_t c = i * nj_ + j, nf = core_.nv_ + 1, nq = kGradFlow + core_.ns_;
        const CellPrim& w = core_.cell(i, j);
        const double V = core_.volume_[c], v = nt_[c];
        double diag = 0.0, right = 0.0, reach = 0.0;
        double gz = 0.0, gr = 0.0, rz = 0.0, rr = 0.0;   // ∇ν̃, ∇ρ (Green–Gauss, V ile çarpılmış)
        west_[c] = east_[c] = south_[c] = north_[c] = 0.0;
        // out: yüzün hücreye göre dışa bakışı; other < 0 → sınır, nb değeri verilir.
        const auto face = [&](const typename RxCore<Gas>::Face& f, double mass, double out,
                              const std::ptrdiff_t other, double nb, double rho_nb, double mu_nb,
                              bool diffuse, double* link) {
            const double leaving = out * mass;
            const double inflow = std::max(0.0, -leaving);
            double g = 0.0;
            if (diffuse && f.area > 0.0) {
                const double d = f.geo.dz * f.nz + f.geo.dr * f.nr;
                const double mean = 0.5 * (v + nb), rho = 0.5 * (w.rho + rho_nb);
                g = viscous::sa_diffusion_coefficient(rho, mean, 0.5 * (mu_[c] + mu_nb)) /
                    viscous::sa::sigma * f.area / d;
            }
            right += (inflow + g) * (nb - v);
            diag += inflow + g;
            if (other >= 0) *link = inflow + g;
            reach += std::fabs(mass);
            const bool at_wall = diffuse && other < 0;   // duvar yüzünde ν̃ = 0 bilinir
            const double vf = at_wall ? nb : 0.5 * (v + nb), rf = 0.5 * (w.rho + rho_nb);
            gz += out * vf * f.sz;
            gr += out * vf * f.sr;
            rz += out * rf * f.sz;
            rr += out * rf * f.sr;
        };
        const auto inner = [&](std::size_t nb, const typename RxCore<Gas>::Face& f, double mass, double out,
                               double* link) {
            face(f, mass, out, static_cast<std::ptrdiff_t>(nb), nt_[nb],
                 core_.cell(nb / nj_, nb % nj_).rho, mu_[nb], true, link);
        };
        const auto& fw = core_.faces_i_[c];
        const auto& fe = core_.faces_i_[c + nj_];
        const double mw = core_.flux_i_[c * nf], me = core_.flux_i_[(c + nj_) * nf];
        if (i > 0) {
            inner(c - nj_, fw, mw, -1.0, &west_[c]);
        } else {
            const double feed = core_.plate(j) ? v : ratio_ * mu_[c] / w.rho;
            face(fw, mw, -1.0, -1, feed, w.rho, mu_[c], false, nullptr);
        }
        if (i + 1 < ni_) inner(c + nj_, fe, me, 1.0, &east_[c]);
        else face(fe, me, 1.0, -1, v, w.rho, mu_[c], false, nullptr);
        const std::size_t fj = i * (nj_ + 1) + j;
        const auto& fs = core_.faces_j_[fj];
        const auto& fn = core_.faces_j_[fj + 1];
        if (j > 0) inner(c - 1, fs, core_.flux_j_[fj * nf], -1.0, &south_[c]);
        else face(fs, core_.flux_j_[fj * nf], -1.0, -1, v, w.rho, mu_[c], false, nullptr);
        if (j + 1 < nj_) {
            inner(c + 1, fn, core_.flux_j_[(fj + 1) * nf], 1.0, &north_[c]);
        } else {                                   // duvar: ν̃ = 0, difüzyon laminer
            face(fn, core_.flux_j_[(fj + 1) * nf], 1.0, -1, 0.0, w.rho, mu_[c], true, nullptr);
        }
        // Eksenel simetride Green–Gauss radyal bileşeni kapalı yüzey için düzeltilir:
        // ∮φ n dS = V ∇φ + φ 2πA_düzlem e_r.
        const double hoop = kTwoPi * core_.planar_[c];
        gr -= v * hoop;
        rr -= w.rho * hoop;
        const double omega = std::fabs(core_.gz_[c * nq + 1] - core_.gr_[c * nq]);
        const viscous::SaSource s = viscous::sa_source(w.rho, v, mu_[c], omega, distance_[c]);
        const double nu = mu_[c] / w.rho;
        const double cross = (viscous::sa::cb2 * w.rho * (gz * gz + gr * gr) -
                              (nu + v) * (gz * rz + gr * rr)) / (viscous::sa::sigma * V * V);
        right += V * (s.production - s.destruction + cross);
        diag += V * w.rho * std::max(-s.derivative, 0.0);
        // Sözde zaman: kütlenin hücreyi yenileme süresi ve kayma hızı.
        diag += (0.5 * reach + V * w.rho * omega) / cfl;
        diag_[c] = diag;
        right_[c] = right;
    }

    void line(std::size_t i, std::vector<double>& gamma) {
        double* const x = delta_.data() + i * nj_;
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = i * nj_ + j;
            double b = right_[c];
            if (i > 0) b += west_[c] * delta_[c - nj_];
            if (i + 1 < ni_) b += east_[c] * delta_[c + nj_];
            const double pivot = diag_[c] - (j > 0 ? south_[c] * gamma[j - 1] : 0.0);
            gamma[j] = north_[c] / pivot;
            x[j] = (b + (j > 0 ? south_[c] * x[j - 1] : 0.0)) / pivot;
        }
        for (std::size_t j = nj_ - 1; j-- > 0;) x[j] += gamma[j] * x[j + 1];
    }

    RxCore<Gas>& core_;
    std::size_t ni_, nj_;
    double ratio_;
    std::vector<double> nt_, delta_, mu_, distance_, west_, east_, south_, north_, diag_, right_;
};

}  // namespace hrma::native::rx
