#include "sanitize.h"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <string>

namespace igdown::fs {
namespace {

bool is_illegal(unsigned char c) {
    // Windows reserved characters plus control characters and NUL.
    if (c < 0x20) return true;
    switch (c) {
        case '<': case '>': case ':': case '"':
        case '/': case '\\': case '|': case '?': case '*':
            return true;
        default:
            return false;
    }
}

bool is_replacement(unsigned char c) {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\f' || c == '\v';
}

bool is_reserved_windows_name(const std::string& base) {
    static const char* const reserved[] = {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    };
    for (size_t i = 0; i < sizeof(reserved) / sizeof(reserved[0]); ++i) {
        if (base == reserved[i]) return true;
    }
    return false;
}

}  // namespace

std::string sanitize_filename(const std::string& input) {
    std::string out;
    out.reserve(input.size());

    // First pass: replace illegal characters with '_' (keeping uppercase hex
    // encoding is unnecessary); collapse whitespace; drop control chars.
    std::string cleaned;
    cleaned.reserve(input.size());
    bool pending_space = false;
    for (unsigned char uch : input) {
        if (is_illegal(uch)) {
            cleaned.push_back('_');
            pending_space = false;
        } else if (is_replacement(uch)) {
            pending_space = true;
        } else {
            if (pending_space) {
                cleaned.push_back(' ');
                pending_space = false;
            }
            cleaned.push_back(static_cast<char>(uch));
        }
    }
    if (pending_space) cleaned.push_back(' ');

    // Trim leading/trailing dots and spaces.
    std::string trimmed;
    size_t start = 0;
    size_t end = cleaned.size();
    while (start < end && (cleaned[start] == '.' || cleaned[start] == ' ')) ++start;
    while (end > start && (cleaned[end - 1] == '.' || cleaned[end - 1] == ' ')) --end;
    trimmed = cleaned.substr(start, end - start);

    if (trimmed.empty()) {
        trimmed = "unnamed";
    }

    // Reserved device names and "." / ".." are not usable as components.
    if (trimmed == "." || trimmed == "..") {
        trimmed = "_" + trimmed;
    } else {
        size_t dot = trimmed.find('.');
        std::string base = trimmed.substr(0, dot == std::string::npos ? trimmed.size() : dot);
        std::string suffix;
        for (size_t i = 0; i < base.size(); ++i) {
            suffix += static_cast<char>(std::toupper(static_cast<unsigned char>(base[i])));
        }
        if (is_reserved_windows_name(suffix)) {
            trimmed = "_" + trimmed;
        }
    }

    // Post-process: replace any remaining whitespace that may have come from
    // bytes we could not classify plus stray underscores introduced by the
    // reserved-name prefix are preserved as-is.
    return trimmed;
}

std::string sanitize_username(const std::string& input) {
    std::string out;
    out.reserve(input.size());
    for (unsigned char c : input) {
        unsigned char low = static_cast<unsigned char>(std::tolower(c));
        if ((low >= 'a' && low <= 'z') || (low >= '0' && low <= '9') ||
            c == '.' || c == '_') {
            out.push_back(static_cast<char>(low));
        }
    }
    // Usernames cannot start or end with a period, and cannot contain "..".
    while (!out.empty() && out.front() == '.') out.erase(out.begin());
    while (!out.empty() && out.back() == '.') out.pop_back();
    std::string cleaned;
    cleaned.reserve(out.size());
    bool prev_dot = false;
    for (char c : out) {
        if (c == '.') {
            if (prev_dot) continue;  // squash ".."
            prev_dot = true;
        } else {
            prev_dot = false;
        }
        cleaned.push_back(c);
    }
    if (cleaned.empty()) cleaned = "unknown";
    return cleaned;
}

std::string truncate_filename(const std::string& input, size_t max_bytes) {
    if (input.size() <= max_bytes) return input;

    // Preserve the extension (up to 8 bytes) then keep as much stem as fits.
    size_t dot = input.rfind('.');
    std::string ext;
    size_t stem_end = input.size();
    if (dot != std::string::npos && dot > 0 &&
        input.size() - dot <= 8 && input.size() - dot > 1) {
        ext = input.substr(dot);
        stem_end = dot;
    }
    size_t stem_limit = max_bytes > ext.size() ? max_bytes - ext.size() : 0;
    std::string stem = input.substr(0, std::min(stem_end, stem_limit));
    return stem + ext;
}

}  // namespace igdown::fs