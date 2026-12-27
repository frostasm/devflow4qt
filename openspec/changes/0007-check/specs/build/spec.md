## MODIFIED Requirements

### Requirement: Commands that remove a folder
`build`, and every command that builds in the same folders, SHALL NOT remove or empty one itself. It SHALL show a command that does so only for a folder in the project that is a build of this project and holds
no other build folder, no folder that the tool keeps for itself, no file that git knows, and nothing that the command itself needs. The message SHALL say that everything in the folder is removed.

#### Scenario: Folder around other builds
- **WHEN** there is `build/dev`, a preset names the folder `build/` itself, and it is built with Qt 6.8.3 and then with `--qt-path` for 6.10.1
- **THEN** the first run builds the project and leaves `build/dev` as it was
- **AND** the second one ends with 2, and shows no command that removes `build/`

#### Scenario: Files that are no build
- **WHEN** a preset names the folder `build/`, git knows a file in it, and it is built with Qt 6.8.3 and then with `--qt-path` for 6.10.1
- **THEN** the second run ends with 2, and shows no command that removes the folder

#### Scenario: Copied cache
- **WHEN** a preset names the folder `docs/`, which has files of the project and a copy of the `CMakeCache.txt` of another build, and `devflow4qt build` runs with it
- **THEN** the exit status is 2, nothing is changed there, and the output shows no command that removes the folder

#### Scenario: Project that was moved
- **WHEN** a project was built with `devflow4qt build`, its folder gets another name, and `devflow4qt build` runs, also after `CMakeCache.txt` was deleted
- **THEN** the exit status is 2, and the output says that the project was moved or copied and shows the command that removes the build folder
