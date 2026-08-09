cmake_minimum_required(VERSION 3.16)
project(igdown_core VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(PYBIND11_FINDPYTHON ON)

if(DEFINED ENV{VIRTUAL_ENV})
    set(CMAKE_PREFIX_PATH "$ENV{VIRTUAL_ENV};$ENV{VIRTUAL_ENV}/lib/python3.13/site-packages;${CMAKE_PREFIX_PATH}")
    find_package(Python3 COMPONENTS Interpreter Development REQUIRED)
    find_package(pybind11 CONFIG REQUIRED)
else()
    find_package(Python3 COMPONENTS Interpreter Development REQUIRED)
    find_package(pybind11 CONFIG REQUIRED)
endif()

set(LIB_OUTPUT_DIR "${CMAKE_CURRENT_SOURCE_DIR}/src/python/app/native")
file(MAKE_DIRECTORY "${LIB_OUTPUT_DIR}")

pybind11_add_module(_igdown_core
    src/cpp/bindings/module.cpp
    src/cpp/core/sanitize.cpp
    src/cpp/core/filesystem.cpp
    src/cpp/core/hashing.cpp
)

target_include_directories(_igdown_core PRIVATE src/cpp)
target_compile_options(_igdown_core PRIVATE -O3 -Wall -Wextra)
set_target_properties(_igdown_core PROPERTIES
    PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${LIB_OUTPUT_DIR}"
)

install(TARGETS _igdown_core LIBRARY DESTINATION "${LIB_OUTPUT_DIR}")