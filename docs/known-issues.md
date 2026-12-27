# Known issues

Known problems of this project, including problems found on unsupported platforms (see
[Platforms](../README.md#platforms) in the README). For each problem, say what happens, where
(the platform, version or environment) and whether it is still open.

- **`.clang-format-ignore` does nothing in a folder whose path has a pair of brackets**, such as `/home/user/app [old]`, so `format` formats the files that
  it names. clang-format 23.1.8 on Linux takes the path of its folder as a part of the pattern. Other signs such as `*` do no harm. Open; a
  `.clang-format` with `DisableFormat: true` works in such a folder.
