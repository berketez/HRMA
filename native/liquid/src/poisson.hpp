// poisson.hpp — değişken katsayılı basınç Poisson çözücüsü.
//
// Her hücrede  Σ_yüzey k_f (p_c − p_nb) + s_c p_c = b_c.  k_f ≥ 0 yüzey
// iletkenliği (kesik yüzey açıklığı / (ρ_f dx²)); s_c basınç sınırlı
// açıklıkların iletkenliği (Dirichlet). Matris simetrik, yarı kesin pozitif.
//
// Yöntem: eşlenik gradyan, ön koşullayıcı tek simetrik V-çevrimi (kırmızı-
// siyah Gauss–Seidel; parça parça sabit taşıma, kaba iletkenlik = ince
// yüzeylerin toplamı / kabalaşan yön için 2). Kapalı tankta (s = 0) sabit
// çekirdek dışlanır.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>
#include <string>
#include <vector>

#include "field.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::liquid {

class SolverFailure : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

struct MgLevel {
    Layout lay;
    std::array<Field<double>, 3> k;  // yüzey iletkenliği
    Field<double> sink, diag, inv_diag, x, b, r;
    std::array<int, 3> ratio{1, 1, 1};  // bir ÜST (ince) düzeyden kabalaşma

    void allocate() {
        for (auto& f : k) f.assign(lay.size, 0.0);
        for (Field<double>* f : {&sink, &diag, &inv_diag, &x, &b, &r})
            f->assign(lay.size, 0.0);
    }
    template <class F>
    void rows(F&& f) const {
        for (int kz = 0; kz < lay.n[2]; ++kz)
            for (int j = 0; j < lay.n[1]; ++j) f(j, kz, lay.id(0, j, kz));
    }
};

class PoissonSolver {
public:
    void build(const Layout& fine) {
        levels_.clear();
        MgLevel top;
        top.lay = fine;
        levels_.push_back(top);
        levels_.back().allocate();
        while (true) {
            const Layout& f = levels_.back().lay;
            std::array<int, 3> ratio{1, 1, 1};
            std::array<int, 3> m = f.n;
            bool any = false;
            for (int d = 0; d < f.dim; ++d) {
                if (f.n[d] >= 4) {
                    ratio[d] = 2;
                    m[d] = (f.n[d] + 1) / 2;
                    any = true;
                }
            }
            if (!any) break;
            MgLevel c;
            // Kaba düzeyin boyutu nz = 1'e inse bile dim korunur.
            c.lay = f;
            c.lay.n = m;
            const std::size_t sx =
                static_cast<std::size_t>(m[0] + 2 * f.g[0] + 1);
            const std::size_t sy =
                static_cast<std::size_t>(m[1] + 2 * f.g[1] + 1);
            const std::size_t sz =
                f.dim == 3 ? static_cast<std::size_t>(m[2] + 2 * f.g[2] + 1) : 1;
            c.lay.stride = {1, sx, sx * sy};
            c.lay.size = sx * sy * sz;
            c.ratio = ratio;
            c.allocate();
            levels_.push_back(c);
        }
        d_.assign(fine.size, 0.0);
        q_.assign(fine.size, 0.0);
    }

    MgLevel& fine() { return levels_.front(); }

    // İnce düzey k ve sink doldurulduktan sonra çağrılır.
    void setup() {
        for (std::size_t l = 1; l < levels_.size(); ++l) coarsen(levels_[l - 1], levels_[l]);
        singular_ = true;
        for (auto& L : levels_) {
            L.rows([&](int, int, std::size_t id0) {
                for (int i = 0; i < L.lay.n[0]; ++i) {
                    const std::size_t id = id0 + static_cast<std::size_t>(i);
                    double s = L.sink[id];
                    if (s > 0.0) singular_ = false;
                    for (int d = 0; d < L.lay.dim; ++d)
                        s += L.k[d][id] + L.k[d][id + L.lay.stride[d]];
                    L.diag[id] = s;
                    L.inv_diag[id] = s > 0.0 ? 1.0 / s : 0.0;
                }
            });
        }
    }

    // x: başlangıç tahmini ve sonuç. tol: |r|∞ üst sınırı (b birimi).
    int solve(double tol, int max_iter, double* final_residual) {
        MgLevel& L = levels_.front();
        remove_mean(L, L.b);
        residual(L);
        double rmax = norm_inf(L, L.r);
        int it = 0;
        double rz_old = 0.0;
        // Ön koşullayıcı L.x/L.b'yi kullanmaz: V-çevrimi z_ için ayrı düzey-0
        // kopyası gerektirir; x ve b burada saklanır.
        if (x_.size() != L.lay.size) {
            x_.assign(L.lay.size, 0.0);
        }
        copy(L, L.x, x_);
        copy(L, L.r, res_);
        while (rmax > tol) {
            if (it >= max_iter) {
                throw SolverFailure(
                    "basınç Poisson çözümü yakınsamadı: " + std::to_string(it) +
                    " yineleme, |r|∞ = " + std::to_string(rmax) +
                    ", tolerans " + std::to_string(tol));
            }
            copy(L, res_, L.b);
            vcycle(0);
            remove_mean(L, L.x);
            const double rz = dot(L, res_, L.x);
            const double beta = it == 0 ? 0.0 : rz / rz_old;
            rz_old = rz;
            axpby(L, 1.0, L.x, beta, d_);
            apply(L, d_, q_);
            const double dq = dot(L, d_, q_);
            if (!(dq > 0.0)) {
                throw SolverFailure("basınç Poisson matrisi pozitif değil (d·Ad = " +
                                    std::to_string(dq) + ")");
            }
            const double a = rz / dq;
            axpby(L, a, d_, 1.0, x_);
            axpby(L, -a, q_, 1.0, res_);
            rmax = norm_inf(L, res_);
            ++it;
        }
        copy(L, x_, L.x);
        if (final_residual) *final_residual = rmax;
        return it;
    }

private:
    static void coarsen(const MgLevel& f, MgLevel& c) {
        for (auto& k : c.k) std::fill(k.raw(), k.raw() + k.size(), 0.0);
        std::fill(c.sink.raw(), c.sink.raw() + c.sink.size(), 0.0);
        const auto& r = c.ratio;
        for (int kz = 0; kz < f.lay.n[2]; ++kz)
            for (int j = 0; j < f.lay.n[1]; ++j)
                for (int i = 0; i < f.lay.n[0]; ++i) {
                    const std::size_t id = f.lay.id(i, j, kz);
                    const std::size_t ic = c.lay.id(i / r[0], j / r[1], kz / r[2]);
                    c.sink[ic] += f.sink[id];
                    const int ix[3] = {i, j, kz};
                    for (int d = 0; d < f.lay.dim; ++d) {
                        if (ix[d] == 0 || ix[d] % r[d] != 0) continue;
                        c.k[d][ic] += f.k[d][id] / static_cast<double>(r[d]);
                    }
                }
    }

    template <class A>
    static double offsum(const MgLevel& L, const A& x, std::size_t id) {
        double s = 0.0;
        for (int d = 0; d < L.lay.dim; ++d) {
            const std::size_t st = L.lay.stride[d];
            s += L.k[d][id] * x[id - st] + L.k[d][id + st] * x[id + st];
        }
        return s;
    }

    static void sweep(MgLevel& L, int color) {
        for (int kz = 0; kz < L.lay.n[2]; ++kz)
            for (int j = 0; j < L.lay.n[1]; ++j) {
                const std::size_t id0 = L.lay.id(0, j, kz);
                for (int i = (j + kz + color) & 1; i < L.lay.n[0]; i += 2) {
                    const std::size_t id = id0 + static_cast<std::size_t>(i);
                    L.x[id] = (L.b[id] + offsum(L, L.x, id)) * L.inv_diag[id];
                }
            }
    }

    static void residual(MgLevel& L) {
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                if (L.inv_diag[id] == 0.0) {
                    L.r[id] = 0.0;
                    continue;
                }
                L.r[id] = L.b[id] + offsum(L, L.x, id) - L.x[id] * L.diag[id];
            }
        });
    }

    static void apply(const MgLevel& L, const Field<double>& x, Field<double>& y) {
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                y[id] = L.inv_diag[id] == 0.0
                            ? 0.0
                            : x[id] * L.diag[id] - offsum(L, x, id);
            }
        });
    }

    void vcycle(std::size_t l) {
        MgLevel& L = levels_[l];
        std::fill(L.x.raw(), L.x.raw() + L.x.size(), 0.0);
        const bool last = l + 1 == levels_.size();
        const int nu = last ? 12 : 2;
        for (int s = 0; s < nu; ++s) {
            sweep(L, 0);
            sweep(L, 1);
        }
        if (!last) {
            residual(L);
            MgLevel& C = levels_[l + 1];
            std::fill(C.b.raw(), C.b.raw() + C.b.size(), 0.0);
            const auto& r = C.ratio;
            for (int kz = 0; kz < L.lay.n[2]; ++kz)
                for (int j = 0; j < L.lay.n[1]; ++j)
                    for (int i = 0; i < L.lay.n[0]; ++i)
                        C.b[C.lay.id(i / r[0], j / r[1], kz / r[2])] +=
                            L.r[L.lay.id(i, j, kz)];
            vcycle(l + 1);
            for (int kz = 0; kz < L.lay.n[2]; ++kz)
                for (int j = 0; j < L.lay.n[1]; ++j)
                    for (int i = 0; i < L.lay.n[0]; ++i) {
                        const std::size_t id = L.lay.id(i, j, kz);
                        if (L.inv_diag[id] != 0.0)
                            L.x[id] += C.x[C.lay.id(i / r[0], j / r[1], kz / r[2])];
                    }
        }
        for (int s = 0; s < nu; ++s) {
            sweep(L, 1);
            sweep(L, 0);
        }
    }

    void remove_mean(MgLevel& L, Field<double>& f) const {
        if (!singular_) return;
        double s = 0.0;
        double n = 0.0;
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                if (L.inv_diag[id] != 0.0) {
                    s += f[id];
                    n += 1.0;
                }
            }
        });
        if (n == 0.0) return;
        s /= n;
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                if (L.inv_diag[id] != 0.0) f[id] -= s;
            }
        });
    }

    static double dot(const MgLevel& L, const Field<double>& a, const Field<double>& b) {
        double s = 0.0;
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                s += a[id] * b[id];
            }
        });
        return s;
    }
    static void axpby(const MgLevel& L, double a, const Field<double>& x, double b,
                      Field<double>& y) {
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i) {
                const std::size_t id = id0 + static_cast<std::size_t>(i);
                y[id] = a * x[id] + b * y[id];
            }
        });
    }
    static double norm_inf(const MgLevel& L, const Field<double>& a) {
        double s = 0.0;
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i)
                s = std::max(s, std::fabs(a[id0 + static_cast<std::size_t>(i)]));
        });
        return s;
    }
    static void copy(const MgLevel& L, const Field<double>& a, Field<double>& b) {
        if (b.size() != a.size()) b.assign(a.size(), 0.0);
        L.rows([&](int, int, std::size_t id0) {
            for (int i = 0; i < L.lay.n[0]; ++i)
                b[id0 + static_cast<std::size_t>(i)] =
                    a[id0 + static_cast<std::size_t>(i)];
        });
    }

    std::vector<MgLevel> levels_;
    Field<double> d_, q_, x_, res_;
    bool singular_ = false;
};

}  // namespace hrma::native::liquid
