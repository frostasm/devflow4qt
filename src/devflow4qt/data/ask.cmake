# Tells what a preset sets, for `presets.py`, which starts it with these options:
# `--preset NAME -N -DDEVFLOW4QT_ASK_FILE=FILE -DDEVFLOW4QT_ASK_PYTHON=PYTHON -C ask.cmake`.
# Only `-D` wins over the preset, which could change variables of the environment.

# Otherwise `if()` takes a word in quotes for the name of a variable.
cmake_policy(VERSION 3.21)
get_cmake_property(names CACHE_VARIABLES)
set(count 0)
foreach(name IN LISTS names)
    get_property(type CACHE "${name}" PROPERTY TYPE)
    # CMake itself puts such ones there, as CMAKE_ROOT.
    if(type STREQUAL "INTERNAL" AND name MATCHES "^CMAKE_")
        continue()
    endif()
    get_property(value CACHE "${name}" PROPERTY VALUE)
    # Numbers, so that no name can be that of another variable.
    set(ENV{DEVFLOW4QT_ASK_NAME_${count}} "${name}")
    set(ENV{DEVFLOW4QT_ASK_VALUE_${count}} "${value}")
    math(EXPR count "${count} + 1")
endforeach()
# Python sets this variable itself when the locale is C.
set(ENV{DEVFLOW4QT_ASK_LC_CTYPE} "$ENV{LC_CTYPE}")
execute_process(
    COMMAND "${DEVFLOW4QT_ASK_PYTHON}" -I -S "${CMAKE_CURRENT_LIST_DIR}/answer.py"
        "${DEVFLOW4QT_ASK_FILE}" "${CMAKE_BINARY_DIR}" ${count}
    COMMAND_ERROR_IS_FATAL ANY
)
