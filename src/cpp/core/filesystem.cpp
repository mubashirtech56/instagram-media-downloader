#include "filesystem.h"

#include <filesystem>
#include <fstream>
#include <system_error>
#include <vector>

namespace igdown::fsx {
namespace fs = std::filesystem;

bool mkdirs(const std::string& path) {
    if (path.empty()) return true;
    std::error_code ec;
    fs::create_directories(path, ec);
    if (ec) return false;
    std::error_code ec2;
    return fs::is_directory(path, ec2);
}

bool ensure_parent(const std::string& file_path) {
    fs::path p(file_path);
    fs::path parent = p.parent_path();
    if (parent.empty()) return true;
    std::error_code ec;
    fs::create_directories(parent, ec);
    if (ec) return false;
    return true;
}

int64_t file_size(const std::string& path) {
    std::error_code ec;
    auto n = fs::file_size(path, ec);
    if (ec) return -1;
    return static_cast<int64_t>(n);
}

bool exists(const std::string& path) {
    std::error_code ec;
    return fs::exists(path, ec) && !ec;
}

bool remove_file(const std::string& path) {
    std::error_code ec;
    fs::remove(path, ec);
    return !ec;
}

bool move_file(const std::string& src, const std::string& dst, bool mkdir_dest_parent) {
    if (mkdir_dest_parent) {
        if (!ensure_parent(dst)) return false;
    }
    std::error_code ec;
    fs::rename(src, dst, ec);
    if (!ec) return true;
    // Cross-device or other rename failure: copy then delete.
    std::error_code err_copy;
    fs::copy_file(src, dst, fs::copy_options::overwrite_existing, err_copy);
    if (err_copy) return false;
    std::error_code err_del;
    fs::remove(src, err_del);
    return !err_del;
}

std::pair<bool, std::vector<std::string>> list_files(const std::string& dir) {
    std::vector<std::string> out;
    std::error_code ec;
    for (auto it = fs::directory_iterator(dir, ec); it != fs::directory_iterator();
         it.increment(ec)) {
        if (ec) return {false, {}};
        if (it->is_regular_file()) out.push_back(it->path().filename().string());
    }
    if (ec) return {false, {}};
    return {true, std::move(out)};
}

int64_t count_files(const std::string& dir) {
    std::error_code ec;
    int64_t count = 0;
    for (auto it = fs::directory_iterator(dir, ec); it != fs::directory_iterator();
         it.increment(ec)) {
        if (ec) return -1;
        if (it->is_regular_file()) ++count;
    }
    return ec ? -1 : count;
}

}  // namespace igdown::fsx