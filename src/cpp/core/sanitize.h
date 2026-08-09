#pragma once

#include <string>

namespace igdown::fs {

/**
 * Sanitize a raw string so it is safe to use as a single filesystem
 * component name on Linux, macOS and Windows.
 *
 * Removes path separators and other illegal characters, strips control
 * characters, collapses runs of whitespace, trims leading/trailing dots and
 * spaces, rejects reserved Windows device names and reserves "." and "..".
 */
std::string sanitize_filename(const std::string& input);

/**
 * Sanitize an Instagram username (or a value extracted from a profile URL).
 * Usernames are required to look like `[a-zA-Z0-9._]+`; anything else is
 * stripped so the result is always safe to use as a directory name.
 */
std::string sanitize_username(const std::string& input);

/**
 * Truncate a filename so it stays below `max_bytes` while preserving the
 * file extension when present.
 */
std::string truncate_filename(const std::string& input, size_t max_bytes);

}  // namespace igdown::fs