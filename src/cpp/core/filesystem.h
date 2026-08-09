#pragma once

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace igdown::fsx {

/**
 * Recursively create a directory. Returns true when the directory exists
 * after the call (either created or already present), false on failure.
 */
bool mkdirs(const std::string& path);

/**
 * Create the parent directory chain for a file path. Returns true on
 * success (or when no parent is needed), false on failure.
 */
bool ensure_parent(const std::string& file_path);

/** File size in bytes, or -1 when the file is missing/unreadable. */
int64_t file_size(const std::string& path);

/** Existence check that never throws. */
bool exists(const std::string& path);

/** Remove a file, ignoring "not found". Returns false on other errors. */
bool remove_file(const std::string& path);

/**
 * Rename/move a file, creating the destination parent directory first when
 * requested. Falls back to copy+delete when a cross-device move fails.
 * Atomic where possible.
 */
bool move_file(const std::string& src, const std::string& dst, bool mkdir_dest_parent);

/**
 * List regular file names (no directories) inside a directory.
 * Returns (ok, names). ok is false on error.
 */
std::pair<bool, std::vector<std::string>> list_files(const std::string& dir);

/** Number of files (top level only) in a directory. -1 on error. */
int64_t count_files(const std::string& dir);

}  // namespace igdown::fsx