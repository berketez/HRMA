// mb_topology.hpp — çok bloklu yapısal ızgaranın BAĞLANTI tablosu (COKBLOK).
//
// Ne tutar: blok boyları (ni, nj) ve her blok yüzünü (IMin, IMax, JMin, JMax)
// örten YAMA'lar. Yama ya sınır koşuludur ya da başka bir blokla bire-bir
// (düğümü düğümüne çakışan) arayüzdür. Geometri burada YOKTUR (mb_grid.hpp).
//
// Sözleşme
// --------
// * Dizinleme native/cfd/SOZLESME.md: hücre i*nj + j; i akış yönü, j = 0 eksen
//   tarafı. IMin/IMax yüzlerinin teğet dizini j, JMin/JMax yüzlerininki i'dir.
// * Arayüz YALNIZ aynı yönlü blokları bağlar: a.IMax ⟷ b.IMin, a.JMax ⟷
//   b.JMin. Döndürülmüş/ters çevrilmiş bağlantı bu ızgara ailesinde gerekmez;
//   desteklenmediği için kurulamaz (sessiz yanlış eşleme olmasın).
// * Her yüzün her hücresi TAM BİR yamayla örtülür. Boşluk ve örtüşme adlı ret.
// * Arayüz vericisi, dikine en az kGhostLayers hücre derin olmalıdır (iki
//   hayalet katmanın ikisi de verici bloğun İÇ hücresidir).
//
// Bir yüz birden çok yamaya bölünebilir (dudak düzleminde: jet girişi + dudak
// duvarı; ortam bloğunun altında: lüle dış duvarı + jet arayüzü). NASA'nın
// Wind-US el kitabı bölge sınırının iç ızgara düzlemi gibi ele alınmasını
// ister (Yoder, NASA/TM-2016-219145, s. 62); bu yüzden arayüz bire-birdir ve
// tek blokla BİT-AYNI kalıntı verir (tests/cfd_native/test_mb_exchange.py).
#pragma once

#include <array>
#include <cstddef>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"

// Dosya kapsamlı FENV (fpe.hpp kuralı): ilk işlev tanımından önce.
HRMA_FENV_ACCESS_FILE

namespace hrma::native::mb {

// MUSCL-minmod kenar durumu hücre başına ±1 eğim, yüz başına ±2 hücre ister
// (hrma/cfd/euler_core.py limited_slopes + _edge_states): iki katman.
inline constexpr std::size_t kGhostLayers = 2;
// ρ, u_z, u_r, p (ilkel) ya da ρ, ρu_z, ρu_r, ρE (korunumlu).
inline constexpr std::size_t kNumVars = 4;
inline constexpr std::size_t kNumSides = 4;

// Adlı ret: ileti "[kod] ayrıntı". Python'da MultiBlockError (ValueError alt
// sınıfı). Sessiz düzeltme yoktur.
class MultiBlockError : public std::invalid_argument {
public:
    MultiBlockError(const std::string& code, const std::string& detail)
        : std::invalid_argument("[" + code + "] " + detail), code_(code) {}
    const std::string& code() const noexcept { return code_; }

private:
    std::string code_;
};

enum class Side : int { kIMin = 0, kIMax = 1, kJMin = 2, kJMax = 3 };

enum class PatchKind : int {
    kInterface = 0,       // bire-bir blok arayüzü
    kAxis = 1,            // simetri ekseni (r = 0; yüz alanı sıfır)
    kSlipWall = 2,        // kayma duvarı (Euler)
    kNoSlipWall = 3,      // kaymaz duvar (viskoz koşumun MUSCL hayaleti)
    kFarField = 4,        // uzak alan / durgun ortam / eş akış (ambient_bc.hpp)
    kPressureOutlet = 5,  // süpersonikte dışdeğerleme, ses-altında p = p_ortam
    kExternal = 6,        // hayaleti ÇAĞIRAN doldurur (rezervuar girişi vb.)
};

inline const char* side_name(Side s) noexcept {
    switch (s) {
        case Side::kIMin: return "imin";
        case Side::kIMax: return "imax";
        case Side::kJMin: return "jmin";
        case Side::kJMax: return "jmax";
    }
    return "?";
}

inline const char* kind_name(PatchKind k) noexcept {
    switch (k) {
        case PatchKind::kInterface: return "interface";
        case PatchKind::kAxis: return "axis";
        case PatchKind::kSlipWall: return "slip_wall";
        case PatchKind::kNoSlipWall: return "noslip_wall";
        case PatchKind::kFarField: return "far_field";
        case PatchKind::kPressureOutlet: return "pressure_outlet";
        case PatchKind::kExternal: return "external";
    }
    return "?";
}

constexpr Side opposite(Side s) noexcept {
    switch (s) {
        case Side::kIMin: return Side::kIMax;
        case Side::kIMax: return Side::kIMin;
        case Side::kJMin: return Side::kJMax;
        case Side::kJMax: return Side::kJMin;
    }
    return Side::kIMin;
}

constexpr bool is_i_side(Side s) noexcept {
    return s == Side::kIMin || s == Side::kIMax;
}

constexpr std::size_t side_index(Side s) noexcept {
    return static_cast<std::size_t>(s);
}

struct BlockExtent {
    std::size_t ni = 0;
    std::size_t nj = 0;

    constexpr std::size_t num_cells() const noexcept { return ni * nj; }
    // Yüz boyunca (teğet) hücre sayısı.
    constexpr std::size_t tangent_count(Side s) const noexcept {
        return is_i_side(s) ? nj : ni;
    }
    // Yüze dik hücre sayısı.
    constexpr std::size_t normal_count(Side s) const noexcept {
        return is_i_side(s) ? ni : nj;
    }
    // Yüzden depth hücre içerideki (0 = yüze komşu), t teğet dizinli hücre.
    constexpr std::size_t cell_at_depth(Side s, std::size_t depth,
                                        std::size_t t) const noexcept {
        switch (s) {
            case Side::kIMin: return depth * nj + t;
            case Side::kIMax: return (ni - 1 - depth) * nj + t;
            case Side::kJMin: return t * nj + depth;
            case Side::kJMax: return t * nj + (nj - 1 - depth);
        }
        return 0;
    }
};

struct Patch {
    std::size_t block = 0;
    Side side = Side::kIMin;
    std::size_t begin = 0;  // teğet dizin aralığı [begin, end)
    std::size_t end = 0;
    PatchKind kind = PatchKind::kExternal;
    // Yalnız kInterface: verici blok ve vericinin yüzündeki başlangıç.
    // Vericinin yüzü her zaman opposite(side)'dır.
    std::size_t donor_block = 0;
    std::size_t donor_begin = 0;

    std::size_t count() const noexcept { return end - begin; }
};

class Topology {
public:
    std::size_t add_block(std::size_t ni, std::size_t nj, std::string name) {
        require_open("add_block");
        if (ni == 0 || nj == 0) {
            throw MultiBlockError("topoloji/bos_blok",
                                  name + ": ni ve nj en az 1 olmalı");
        }
        blocks_.push_back(BlockExtent{ni, nj});
        names_.push_back(std::move(name));
        return blocks_.size() - 1;
    }

    // a bloğunun MAX yüzünü (IMax ya da JMax) b bloğunun karşı MIN yüzüne
    // bire-bir bağlar; iki yönlü iki yama kurar.
    void connect(std::size_t a, Side a_side, std::size_t a_begin, std::size_t b,
                 std::size_t b_begin, std::size_t count) {
        require_open("connect");
        if (a_side != Side::kIMax && a_side != Side::kJMax) {
            throw MultiBlockError(
                "topoloji/yon",
                "arayüz ilk bloğun imax ya da jmax yüzünden tanımlanır; gelen " +
                    std::string(side_name(a_side)));
        }
        if (a == b) {
            throw MultiBlockError("topoloji/yon",
                                  "blok kendisine bağlanamaz (periyodik sınır "
                                  "bu ızgara ailesinde yok)");
        }
        const Side b_side = opposite(a_side);
        check_range(a, a_side, a_begin, count);
        check_range(b, b_side, b_begin, count);
        check_depth(a, a_side);
        check_depth(b, b_side);
        patches_.push_back(Patch{a, a_side, a_begin, a_begin + count,
                                 PatchKind::kInterface, b, b_begin});
        patches_.push_back(Patch{b, b_side, b_begin, b_begin + count,
                                 PatchKind::kInterface, a, a_begin});
    }

    void set_boundary(std::size_t block, Side side, std::size_t begin,
                      std::size_t end, PatchKind kind) {
        require_open("set_boundary");
        if (kind == PatchKind::kInterface) {
            throw MultiBlockError("topoloji/yon",
                                  "arayüz connect() ile kurulur, set_boundary() "
                                  "ile değil");
        }
        if (end < begin) {
            throw MultiBlockError("topoloji/aralik", "end < begin");
        }
        check_range(block, side, begin, end - begin);
        if (kind == PatchKind::kAxis && side != Side::kJMin) {
            throw MultiBlockError("topoloji/eksen",
                                  "eksen yalnız jmin yüzünde olabilir; gelen " +
                                      label(block, side));
        }
        // Ayna hayaletleri de iki iç hücre okur.
        if (kind == PatchKind::kAxis || kind == PatchKind::kSlipWall ||
            kind == PatchKind::kNoSlipWall) {
            check_depth(block, side);
        }
        patches_.push_back(Patch{block, side, begin, end, kind, 0, 0});
    }

    // Örtü denetimi: her yüzün her hücresi tam bir yamada. Sonra kilitlenir.
    void finalize() {
        require_open("finalize");
        if (blocks_.empty()) {
            throw MultiBlockError("topoloji/bos", "hiç blok yok");
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            for (std::size_t s = 0; s < kNumSides; ++s) {
                const Side side = static_cast<Side>(s);
                std::vector<int> cover(blocks_[b].tangent_count(side), 0);
                for (const Patch& p : patches_) {
                    if (p.block == b && p.side == side) {
                        for (std::size_t t = p.begin; t < p.end; ++t) {
                            ++cover[t];
                        }
                    }
                }
                for (std::size_t t = 0; t < cover.size(); ++t) {
                    if (cover[t] == 0) {
                        throw MultiBlockError(
                            "topoloji/bosluk",
                            label(b, side) + " yüzünde " + std::to_string(t) +
                                ". hücre hiçbir yamayla örtülmemiş");
                    }
                    if (cover[t] > 1) {
                        throw MultiBlockError(
                            "topoloji/ortusme",
                            label(b, side) + " yüzünde " + std::to_string(t) +
                                ". hücre " + std::to_string(cover[t]) +
                                " yamada birden");
                    }
                }
            }
        }
        final_ = true;
    }

    bool is_final() const noexcept { return final_; }
    void require_final(const char* who) const {
        if (!final_) {
            throw MultiBlockError("topoloji/kilitli_degil",
                                  std::string(who) +
                                      " finalize() öncesi çağrıldı");
        }
    }
    std::size_t num_blocks() const noexcept { return blocks_.size(); }
    const BlockExtent& extent(std::size_t b) const { return blocks_.at(b); }
    const std::string& name(std::size_t b) const { return names_.at(b); }
    const std::vector<Patch>& patches() const noexcept { return patches_; }

    std::string label(std::size_t block, Side side) const {
        return names_.at(block) + "." + side_name(side);
    }

private:
    void require_open(const char* who) const {
        if (final_) {
            throw MultiBlockError("topoloji/kilitli",
                                  std::string(who) +
                                      " finalize() sonrası çağrılamaz");
        }
    }
    void check_block(std::size_t block) const {
        if (block >= blocks_.size()) {
            throw MultiBlockError("topoloji/blok_yok",
                                  "blok " + std::to_string(block) + " yok (" +
                                      std::to_string(blocks_.size()) + " blok var)");
        }
    }
    void check_range(std::size_t block, Side side, std::size_t begin,
                     std::size_t count) const {
        check_block(block);
        const std::size_t n = blocks_[block].tangent_count(side);
        if (count == 0 || begin > n || count > n - begin) {
            throw MultiBlockError(
                "topoloji/aralik",
                label(block, side) + ": [" + std::to_string(begin) + ", " +
                    std::to_string(begin + count) + ") aralığı boş ya da yüzün " +
                    std::to_string(n) + " hücresinin dışında");
        }
    }
    void check_depth(std::size_t block, Side side) const {
        if (blocks_[block].normal_count(side) < kGhostLayers) {
            throw MultiBlockError(
                "topoloji/derinlik",
                label(block, side) + ": yüze dik en az " +
                    std::to_string(kGhostLayers) + " hücre gerekir (iki hayalet "
                    "katman iç hücreden dolar)");
        }
    }

    std::vector<BlockExtent> blocks_;
    std::vector<std::string> names_;
    std::vector<Patch> patches_;
    bool final_ = false;
};

}  // namespace hrma::native::mb
