#pragma once

#include "atg.h"
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <unordered_map>
#include <variant>
#include <vector>

namespace soma_mask {

// Input row 64*t + r supplies bit r of each mask for tile t.
// Sizes count array payloads, including the final factor offset.
class Cache {
    using Planes = std::vector<uint64_t>;
    struct Dictionary {
        Planes masks;
        std::vector<uint16_t> keys;
    };

    static std::array<uint64_t, 32> transpose(const uint32_t* rows) {
        std::array<uint64_t, 32> masks{};
        for (unsigned r = 0; r < 64; ++r) {
            for (uint32_t bits = rows[r]; bits; bits &= bits - 1)
                masks[__builtin_ctz(bits)] |= uint64_t{1} << r;
        }
        return masks;
    }

    static atg::Factor factor(const uint32_t* rows) {
        atg::Tile tile;
        std::copy_n(rows, 64, tile.begin());
        return atg::Factor(tile);
    }

    template<class Offset>
    struct Factors {
        std::vector<Offset> offsets;
        std::vector<uint32_t> angles;
        std::vector<uint64_t> supports;

        Factors(const std::vector<uint32_t>& values, size_t count) {
            offsets.reserve(values.size() / 64 + 1);
            angles.reserve(count);
            supports.reserve(count);
            offsets.push_back(0);
            for (size_t i = 0; i < values.size(); i += 64) {
                auto f = factor(values.data() + i);
                double initial = 0, final = 0;
                f.optimize(initial, final);
                for (int j = 0; j < f.rank; ++j) {
                    angles.push_back(static_cast<uint32_t>(f.angle[j]));
                    supports.push_back(f.support[j]);
                }
                offsets.push_back(static_cast<Offset>(angles.size()));
            }
        }

        uint64_t query(size_t tile, unsigned bit) const {
            uint64_t mask = 0;
            for (size_t i = offsets[tile]; i < offsets[tile + 1]; ++i)
                mask ^= supports[i] & (uint64_t{0} - ((angles[i] >> bit) & 1u));
            return mask;
        }
    };

    using Narrow = Factors<uint32_t>;
    using Wide = Factors<uint64_t>;
    std::variant<Planes, Dictionary, Narrow, Wide> data_;
    size_t tiles_, dictionary_bytes_ = SIZE_MAX, factor_bytes_;

public:
    explicit Cache(const std::vector<uint32_t>& values) : tiles_(values.size() / 64) {
        if (values.empty() || values.size() % 64)
            throw std::invalid_argument("Mask cache requires complete, nonempty 64-row tiles");

        // Count first. Basis optimization preserves rank, so only the winning
        // factor layout needs to run it. Each tile has at most 32 factors.
        std::unordered_map<uint64_t, uint16_t> index;
        bool eligible = true;
        size_t count = 0;
        for (size_t i = 0; i < values.size(); i += 64) {
            const auto* rows = values.data() + i;
            count += static_cast<size_t>(factor(rows).rank);
            if (!eligible) continue;
            for (uint64_t mask : transpose(rows)) {
                if (index.size() <= UINT16_MAX) {
                    index.try_emplace(mask, static_cast<uint16_t>(index.size()));
                } else if (index.find(mask) == index.end()) {
                    eligible = false;
                    break;
                }
            }
        }

        const size_t entries = 32 * tiles_;
        if (eligible)
            dictionary_bytes_ = entries * sizeof(uint16_t) + index.size() * sizeof(uint64_t);
        const size_t offset_size = count <= UINT32_MAX ? sizeof(uint32_t) : sizeof(uint64_t);
        const size_t table = (tiles_ + 1) * offset_size;
        constexpr size_t pair_size = sizeof(uint32_t) + sizeof(uint64_t);
        factor_bytes_ = count > (SIZE_MAX - table) / pair_size ? SIZE_MAX : table + count * pair_size;

        // Prefer direct lookup on ties. Store planes and keys in bit-major
        // order so a light can scan consecutive tiles.
        if (bytes() == plane_bytes()) {
            auto& planes = std::get<Planes>(data_);
            planes.resize(entries);
            for (size_t t = 0; t < tiles_; ++t) {
                auto masks = transpose(values.data() + 64 * t);
                for (unsigned b = 0; b < 32; ++b) planes[b * tiles_ + t] = masks[b];
            }
        } else if (bytes() == dictionary_bytes_) {
            auto& dict = data_.emplace<Dictionary>();
            dict.masks.resize(index.size());
            for (const auto& entry : index) dict.masks[entry.second] = entry.first;
            dict.keys.resize(entries);
            for (size_t t = 0; t < tiles_; ++t) {
                auto masks = transpose(values.data() + 64 * t);
                for (unsigned b = 0; b < 32; ++b) dict.keys[b * tiles_ + t] = index.at(masks[b]);
            }
        } else if (count <= UINT32_MAX) {
            data_.emplace<Narrow>(values, count);
        } else {
            data_.emplace<Wide>(values, count);
        }
    }

    uint64_t query(size_t tile, unsigned bit) const {
        if (tile >= tiles_ || bit >= 32) throw std::out_of_range("Mask tile or bit out of range");
        size_t i = bit * tiles_ + tile;
        if (auto* p = std::get_if<Planes>(&data_)) return (*p)[i];
        if (auto* d = std::get_if<Dictionary>(&data_)) return d->masks[d->keys[i]];
        if (auto* f = std::get_if<Narrow>(&data_)) return f->query(tile, bit);
        return std::get<Wide>(data_).query(tile, bit);
    }

    size_t plane_bytes() const noexcept { return tiles_ * 32 * sizeof(uint64_t); }
    size_t dictionary_bytes() const noexcept { return dictionary_bytes_; }
    size_t factor_bytes() const noexcept { return factor_bytes_; }
    size_t bytes() const noexcept { return std::min({plane_bytes(), dictionary_bytes_, factor_bytes_}); }
    const char* mode() const noexcept {
        if (std::holds_alternative<Planes>(data_)) return "plane";
        if (std::holds_alternative<Dictionary>(data_)) return "dictionary";
        return "factor";
    }
};

} // namespace soma_mask
