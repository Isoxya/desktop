# The only Meson build file in the tree.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# GNOME Builder opens this project directly, and the Flatpak manifest
# (io.github.isoxya.Isoxya.yml) builds from the repository root with
# this same file.  There is no second copy to keep in sync.
#
# Release version: isoxya/__init__.py is the single source.  It is read here
# at configure time, so a release only has to change one file.

project(
  'isoxya',
  version: run_command(
    'python3', '-c',
    'import ast, sys; t = ast.parse(open(sys.argv[1]).read()); v = [n.value.value for n in t.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__version__"]; print(v[0] if v else sys.exit("no __version__ in " + sys.argv[1]))',
    join_paths(meson.current_source_dir(), 'isoxya', '__init__.py'),
    check: true,
  ).stdout().strip(),
  meson_version: '>= 0.60.0',
  license: 'GPL-3.0-or-later',
)

app_source = 'isoxya'
datadir = join_paths(get_option('prefix'), get_option('datadir'))
bindir = join_paths(get_option('prefix'), get_option('bindir'))
package_dir = join_paths(get_option('datadir'), 'isoxya', 'isoxya')

package_dirs = ['actions', 'ai', 'app', 'browser', 'command_engine', 'extensions', 'graph', 'platform', 'projects', 'runs', 'secrets', 'settings', 'ui', 'utils', 'variables']
foreach directory : package_dirs
  install_subdir(
    join_paths(app_source, directory),
    install_dir: package_dir,
    exclude_directories: ['__pycache__'],
    exclude_files: ['*.pyc'],
  )
endforeach

# Source and installed layouts share the same assets/ directory: icon_names.py
# and the About page resolve their files relative to the installed package's
# parent, so the whole tree is installed there rather than inside the package.
install_subdir(
  join_paths(app_source, 'assets'),
  install_dir: join_paths(get_option('datadir'), 'isoxya'),
)

# Top-level modules are picked up automatically.  Meson has no glob operator,
# so ask find for the current list at configure time.
top_level_python = []
foreach module : run_command(
  'find',
  join_paths(meson.current_source_dir(), app_source),
  '-maxdepth', '1',
  '-type', 'f',
  '-name', '*.py',
  '-printf', '%f\n',
  check: true,
).stdout().strip().split('\n')
  if module != ''
    top_level_python += join_paths(app_source, module)
  endif
endforeach
install_data(top_level_python, install_dir: package_dir)

install_data(
  join_paths(
    app_source,
    'assets',
    'build-assets',
    'io.github.isoxya.Isoxya.desktop',
  ),
  install_dir: join_paths(get_option('datadir'), 'applications'),
)
install_data(
  join_paths(
    app_source,
    'assets',
    'build-assets',
    'io.github.isoxya.Isoxya.svg',
  ),
  install_dir: join_paths(
    get_option('datadir'),
    'icons',
    'hicolor',
    'scalable',
    'apps',
  ),
)

# The About page reads this copy from the installed package.
install_data(
  join_paths(app_source, 'assets', 'build-assets', 'COPYING'),
  install_dir: join_paths(package_dir, 'build-assets'),
)

# Packaging tools and system license directories expect the project license
# alongside the other installed files.
install_data(
  'COPYING',
  install_dir: join_paths(datadir, 'licenses', 'isoxya'),
)

conf = configuration_data()
conf.set('BINDIR', bindir)
conf.set('DATADIR', datadir)
configure_file(
  input: join_paths(app_source, 'assets', 'build-assets', 'isoxya.in'),
  output: 'isoxya',
  configuration: conf,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)
