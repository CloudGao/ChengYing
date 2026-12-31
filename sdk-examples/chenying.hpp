#pragma once
#include <array>
#include <cmath>
#include <cstdint>
#include <ostream>
#include <regex>
#include <stdexcept>
#include <string>
#include <vector>

namespace chenying {
using RGBLayer = std::array<float, 84>;
struct FrameTime {
    std::int64_t pts, numerator, denominator;
    double seconds() const {
        if (denominator <= 0) throw std::invalid_argument("invalid timebase");
        return static_cast<double>(pts) * numerator / denominator;
    }
};
inline void export_model(std::ostream& out, const std::string& id, unsigned version,
                         const std::vector<RGBLayer>& layers) {
    if (!std::regex_match(id,std::regex("[a-z][a-z0-9_]{1,39}")) || !version ||
        layers.empty() || layers.size()>4) throw std::invalid_argument("invalid manifest");
    for (const auto& layer:layers)
        for (auto v:layer)
            if (!std::isfinite(v) || std::abs(v)>8) throw std::invalid_argument("invalid weight");
    out << "{\"api\":1,\"id\":\"" << id << "\",\"version\":" << version
        << ",\"op\":\"conv\",\"value\":[";
    bool first=true;
    for (const auto& layer:layers) {
        if (!first) out << ",";
        first=false;
        out << "[";
        for (std::size_t i=0;i<layer.size();++i) {
            if (i) out << ",";
            out << layer[i];
        }
        out << "]";
    }
    out << "]}";
}
}
