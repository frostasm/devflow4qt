## MODIFIED Requirements

### Requirement: Folders that are not used
The tool SHALL configure only in a folder that is new or empty, or that belongs to this project, links resolved. The folder `build/` of the project counts as empty when it holds
only other build folders of the project. The tool SHALL change nothing in any other folder, in one that holds the project, or in one that
`docs/project-interface.md` reserves for another command, end with 2, and name the reason and a way that works. It SHALL build nothing in a folder with several configurations.

#### Scenario: Folder of another project
- **WHEN** a preset names a folder outside of the project in which another project was built
- **THEN** the exit status is 2, the output names the other project, and shows no command that removes the folder

#### Scenario: Folder with other files
- **WHEN** a preset names a folder that has files but was never a build folder
- **THEN** the exit status is 2, and the files are unchanged

#### Scenario: Reserved folder
- **WHEN** the folder of a preset is a link to `build/check` of the project, or the folder above the project
- **THEN** the exit status is 2, and nothing is changed there

#### Scenario: Interrupted at first
- **WHEN** the first `devflow4qt build` was stopped while CMake was configuring, and is started again
- **THEN** the project is built with the settings of `dev`

#### Scenario: Several configurations
- **WHEN** a preset uses the generator `Ninja Multi-Config`, and `devflow4qt build` runs with it
- **THEN** nothing is built, the exit status is 2, and the output shows the commands of plain CMake for it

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
