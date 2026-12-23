// mb_exchange.hpp — hayalet hücre deposu, blok arayüzü değişimi, arayüz
// akısı denetimi (COKBLOK).
//
// Hayalet yerleşimi (blok başına dört yüz):  ghost[katman][değişken][t]
//   katman 0 yüze komşu, katman 1 bir dıştaki; t yüz boyunca dizin (i
//   yüzlerinde j, j yüzlerinde i). Hücre içi durum SÖZLEŞME'deki gibi
//   w[değişken][ni][nj] (SoA). Köşe hayaletleri YOK: Euler/MUSCL kalıntısı
//   (yön başına ±2 hücre) onları okumaz. Köşe isteyen viskoz çapraz
//   gradyanlar ayrı karttır.
//
// Arayüzde hayalet = verici bloğun iç hücresinin KOPYASI (aritmetik yok).
// Düğümler bit-aynı (mb_grid.hpp check_interfaces) ve iki yanın kenar durumu
// aynı dört hücreden kurulduğu için arayüz yüzünün akısı iki blokta bit-aynı
// hesaplanır: korunum yapısaldır. interface_flux_defect bunu ÖLÇER,
// impose_interface_flux FMA'lı (fast) yapıda bile zorlar.
//
// Bellek yalnız kurulumda ayrılır; exchange_* ve fill_* çağrılarında ayırma
// yoktur. Yamalar ayrık hayalet dilimlerine yazar, okudukları durum salt
// okunurdur: yama döngüsü ileride (N-8) paralelleştirilebilir.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "mb_grid.hpp"
#include "mb_topology.hpp"
#include "span_checked.hpp"

// Dosya kapsamlı FENV (fpe.hpp kuralı): ilk işlev tanımından önce.
HRMA_FENV_ACCESS_FILE

namespace hrma::native::mb {

class GhostStore {
public:
    GhostStore() = default;
    GhostStore(const Topology& topo, std::size_t num_vars, std::size_t num_layers)
        : num_vars_(num_vars), num_layers_(num_layers) {
        topo.require_final("GhostStore");
        if (num_vars == 0 || num_layers == 0 || num_layers > kGhostLayers) {
            throw MultiBlockError("hayalet/boyut",
                                  "num_vars ≥ 1 ve 1 ≤ num_layers ≤ 2 olmalı");
        }
        std::size_t total = 0;
        offsets_.resize(topo.num_blocks());
        counts_.resize(topo.num_blocks());
        for (std::size_t b = 0; b < topo.num_blocks(); ++b) {
            for (std::size_t s = 0; s < kNumSides; ++s) {
                const std::size_t n =
                    topo.extent(b).tangent_count(static_cast<Side>(s));
                offsets_[b][s] = total;
                counts_[b][s] = n;
                total += num_layers * num_vars * n;
            }
        }
        data_.assign(total, 0.0);
    }

    std::size_t num_vars() const noexcept { return num_vars_; }
    std::size_t num_layers() const noexcept { return num_layers_; }
    std::size_t count(std::size_t b, Side s) const {
        return counts_.at(b)[side_index(s)];
    }

    span_checked<double> layer(std::size_t b, Side s, std::size_t g,
                               std::size_t v) noexcept {
        const std::size_t n = counts_[b][side_index(s)];
        return span_checked<double>(data_.data(), data_.size())
            .subspan(offsets_[b][side_index(s)] + (g * num_vars_ + v) * n, n);
    }
    span_checked<const double> layer(std::size_t b, Side s, std::size_t g,
                                     std::size_t v) const noexcept {
        const std::size_t n = counts_[b][side_index(s)];
        return span_checked<const double>(data_.data(), data_.size())
            .subspan(offsets_[b][side_index(s)] + (g * num_vars_ + v) * n, n);
    }
    void fill(double value) noexcept {
        std::fill(data_.begin(), data_.end(), value);
    }

private:
    std::size_t num_vars_ = 0;
    std::size_t num_layers_ = 0;
    std::vector<std::array<std::size_t, kNumSides>> offsets_;
    std::vector<std::array<std::size_t, kNumSides>> counts_;
    std::vector<double> data_;
};

// Izgara + topoloji + hayaletler. Kurucu bütün kapıları uygular; kurulmuş
// nesne geçerli ızgara demektir.
class MultiBlockDomain {
public:
    MultiBlockDomain(Topology topo, std::vector<NodeGrid> nodes,
                     const std::vector<MetricOrigin>& origins,
                     const QualityLimits& limits)
        : topo_(std::move(topo)), limits_(limits) {
        topo_.require_final("MultiBlockDomain");
        if (nodes.size() != topo_.num_blocks() || origins.size() != nodes.size()) {
            throw MultiBlockError("izgara/boyut",
                                  "blok sayısı ile düğüm/köken sayısı uyuşmuyor");
        }
        grids_.reserve(nodes.size());
        quality_.reserve(nodes.size());
        for (std::size_t b = 0; b < nodes.size(); ++b) {
            const BlockExtent& e = topo_.extent(b);
            if (nodes[b].ni != e.ni || nodes[b].nj != e.nj) {
                throw MultiBlockError("izgara/boyut",
                                      topo_.name(b) +
                                          ": düğüm boyutu topolojiyle uyuşmuyor");
            }
            grids_.push_back(compute_metrics(nodes[b], origins[b], topo_.name(b)));
            quality_.push_back(
                check_block_quality(grids_.back(), limits_, topo_.name(b)));
        }
        interface_growth_ = check_interfaces(topo_, grids_, limits_);
        ghosts_ = GhostStore(topo_, kNumVars, kGhostLayers);
        scalar_ = GhostStore(topo_, 1, 1);
    }

    const Topology& topology() const noexcept { return topo_; }
    const BlockMetrics& grid(std::size_t b) const { return grids_.at(b); }
    const std::vector<BlockMetrics>& grids() const noexcept { return grids_; }
    const BlockQuality& quality(std::size_t b) const { return quality_.at(b); }
    double interface_growth() const noexcept { return interface_growth_; }
    const QualityLimits& limits() const noexcept { return limits_; }
    GhostStore& ghosts() noexcept { return ghosts_; }
    const GhostStore& ghosts() const noexcept { return ghosts_; }
    GhostStore& scalar_ghosts() noexcept { return scalar_; }

private:
    Topology topo_;
    QualityLimits limits_;
    std::vector<BlockMetrics> grids_;
    std::vector<BlockQuality> quality_;
    double interface_growth_ = 1.0;
    GhostStore ghosts_;
    GhostStore scalar_;
};

// Bütün arayüz yamaları: hayalet ← vericinin iç hücresi. fields[b] SoA
// [num_vars][ni][nj]. Değişken kümesinden habersiz kopya: ilkel, korunumlu ya
// da skaler (şok sensörü çarpanı φ, ν̃) aynı işlevle taşınır.
//
// φ neden taşınır: Python kalıntısı MUSCL eğimini hücre başına φ ile çarpar;
// arayüzün öte yanındaki hücrenin eğimi de KENDİ φ'siyle çarpılmazsa iki blok
// aynı yüzde farklı kenar durumu kurar ve korunum bozulur.
inline void exchange_interfaces(const Topology& topo, const double* const* fields,
                                GhostStore& ghosts) {
    const std::size_t num_vars = ghosts.num_vars();
    for (const Patch& p : topo.patches()) {
        if (p.kind != PatchKind::kInterface) {
            continue;
        }
        const BlockExtent& donor = topo.extent(p.donor_block);
        const Side donor_side = opposite(p.side);
        const span_checked<const double> src(fields[p.donor_block],
                                             num_vars * donor.num_cells());
        for (std::size_t g = 0; g < ghosts.num_layers(); ++g) {
            for (std::size_t v = 0; v < num_vars; ++v) {
                const span_checked<double> dst = ghosts.layer(p.block, p.side, g, v);
                const std::size_t base = v * donor.num_cells();
                for (std::size_t t = p.begin; t < p.end; ++t) {
                    dst[t] = src[base + donor.cell_at_depth(donor_side, g,
                                                            t - p.begin +
                                                                p.donor_begin)];
                }
            }
        }
    }
}

// Arayüz yüzünün akı dizinleri: flux_i[v][ni+1][nj], flux_j[v][ni][nj+1].
struct FaceFluxView {
    double* flux_i = nullptr;
    double* flux_j = nullptr;
};

inline std::size_t face_flux_index(const BlockExtent& e, Side s, std::size_t v,
                                   std::size_t t) noexcept {
    if (is_i_side(s)) {
        const std::size_t i = s == Side::kIMax ? e.ni : 0;
        return v * (e.ni + 1) * e.nj + i * e.nj + t;
    }
    const std::size_t j = s == Side::kJMax ? e.nj : 0;
    return v * e.ni * (e.nj + 1) + t * (e.nj + 1) + j;
}

// Arayüz yüzlerinde iki yandan hesaplanan akının en büyük mutlak farkı,
// değişken başına (birim: akının birimi). impose = true ise MIN yanındaki
// akı MAX yanındakiyle DEĞİŞTİRİLİR (fark ondan önce ölçülür): toplam korunum
// iki blok farklı yuvarlansa bile teleskopik kalır.
inline std::array<double, kNumVars> interface_flux_defect(
    const Topology& topo, const std::vector<FaceFluxView>& flux, bool impose) {
    HRMA_FPE_SCOPE(guard, "mb_exchange.interface_flux_defect");
    std::array<double, kNumVars> worst{};
    for (const Patch& p : topo.patches()) {
        if (p.kind != PatchKind::kInterface ||
            (p.side != Side::kIMax && p.side != Side::kJMax)) {
            continue;
        }
        const BlockExtent& ea = topo.extent(p.block);
        const BlockExtent& eb = topo.extent(p.donor_block);
        const bool idir = is_i_side(p.side);
        const double* a = idir ? flux.at(p.block).flux_i : flux.at(p.block).flux_j;
        double* b =
            idir ? flux.at(p.donor_block).flux_i : flux.at(p.donor_block).flux_j;
        for (std::size_t v = 0; v < kNumVars; ++v) {
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const double fa = a[face_flux_index(ea, p.side, v, t)];
                double& fb = b[face_flux_index(eb, opposite(p.side), v,
                                               t - p.begin + p.donor_begin)];
                if (!std::isfinite(fa) || !std::isfinite(fb)) {
                    throw MultiBlockError("durum/sonlu_degil",
                                          topo.label(p.block, p.side) +
                                              " arayüz akısı NaN ya da sonsuz (" +
                                              std::to_string(t) + ". hücre)");
                }
                worst[v] = std::max(worst[v], std::abs(fa - fb));
                if (impose) {
                    fb = fa;
                }
            }
        }
    }
    guard.finish();
    return worst;
}

}  // namespace hrma::native::mb
