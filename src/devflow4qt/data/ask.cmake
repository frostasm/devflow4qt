# Tells what a preset sets. `presets.py` starts it, and names the variables that begin
# with DEVFLOW4QT_ASK_: `cmake -S PROJECT --preset NAME -N -C ask.cmake`.

foreach(name IN ITEMS $ENV{DEVFLOW4QT_ASK_NAMES})
    set(ENV{DEVFLOW4QT_ASK_${name}} "${${name}}")
endforeach()
# Python sets this variable itself when the locale is C.
set(ENV{DEVFLOW4QT_ASK_LC_CTYPE} "$ENV{LC_CTYPE}")
execute_process(
    COMMAND "$ENV{DEVFLOW4QT_ASK_PYTHON}" -I -S "${CMAKE_CURRENT_LIST_DIR}/answer.py"
    COMMAND_ERROR_IS_FATAL ANY
)
