#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cstdint>
#include <string>
#include <vector>

#include "core/filesystem.h"
#include "core/hashing.h"
#include "core/sanitize.h"

namespace py = pybind11;

PYBIND11_MODULE(_igdown_core, m) {
    m.doc() = "Performance-critical filesystem, sanitization and hashing primitives "
              "used by the Instagram profile downloader.";

    // ---- Filename sanitization -------------------------------------------
    m.def("sanitize_filename", &igdown::fs::sanitize_filename,
          "Sanitize a raw string into a safe filesystem component name.",
          py::arg("name"));
    m.def("sanitize_username", &igdown::fs::sanitize_username,
          "Sanitize an Instagram username (or profile URL username).",
          py::arg("username"));
    m.def("truncate_filename", &igdown::fs::truncate_filename,
          "Truncate a filename below max_bytes preserving its extension.",
          py::arg("name"), py::arg("max_bytes") = 255);

    // ---- Filesystem operations -------------------------------------------
    m.def("mkdirs", &igdown::fsx::mkdirs,
          "Recursively create a directory. True if the directory exists after.",
          py::arg("path"));
    m.def("ensure_parent", &igdown::fsx::ensure_parent,
          "Create the parent directory chain for a file path.",
          py::arg("file_path"));
    m.def("file_size", &igdown::fsx::file_size,
          "File size in bytes, or -1 if unreadable/missing.",
          py::arg("path"));
    m.def("exists", &igdown::fsx::exists,
          "Check whether a path exists.",
          py::arg("path"));
    m.def("remove_file", &igdown::fsx::remove_file,
          "Remove a file (ignores not-found). Returns false on other errors.",
          py::arg("path"));
    m.def("move_file", &igdown::fsx::move_file,
          "Move/rename a file (falls back to copy+delete across devices).",
          py::arg("src"), py::arg("dst"), py::arg("mkdir_dest_parent") = true);
    m.def("list_files", &igdown::fsx::list_files,
          "List top-level regular file names in a directory.",
          py::arg("dir"));
    m.def("count_files", &igdown::fsx::count_files,
          "Count top-level regular files in a directory (-1 on error).",
          py::arg("dir"));

    // ---- Hashing -----------------------------------------------------------
    m.def("hash_bytes", &igdown::hash::hash_bytes,
          "xxHash64 of an in-memory byte string, returned as hex.",
          py::arg("data"));
    m.def("hash_file_xxh64", &igdown::hash::hash_file_xxh64,
          "Streaming xxHash64 of a file, returned as hex. Empty string on I/O error.",
          py::arg("path"));
}