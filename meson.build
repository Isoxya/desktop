# The only Meson build file in the tree.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# GNOME Builder opens this project directly, and the Flatpak manifest
# (com.github.allaeddineomc.webstudio.yml) builds from the repository root with
# this same file.  There is no second copy to keep in sync.
#
# Release version: webstudio/__init__.py is the single source.  It is read here
# at configure time, so a release only has to change one file.

project(
  'webstudio',
  version: run_command(
    'python3', '-c',
    'import ast, sys; t = ast.parse(open(sys.argv[1]).read()); v = [n.value.value for n in t.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__version__"]; print(v[0] if v else sys.exit("no __version__ in " + sys.argv[1]))',
    join_paths(meson.current_source_dir(), 'webstudio', '__init__.py'),
    check: true,
  ).stdout().strip(),
  meson_version: '>= 0.60.0',
  license: 'GPL-3.0-or-later',
)

app_source = 'webstudio'
datadir = join_paths(get_option('prefix'), get_option('datadir'))
bindir = join_paths(get_option('prefix'), get_option('bindir'))
package_dir = join_paths(get_option('datadir'), 'webstudio', 'webstudio')

package_dirs = ['actions', 'ai', 'app', 'browser', 'command_engine', 'command_palette', 'extensions', 'graph', 'icons', 'platform', 'project', 'projects', 'runs', 'secrets', 'settings', 'ui', 'utils', 'variables']
foreach directory : package_dirs
  install_subdir(
    join_paths(app_source, directory),
    install_dir: package_dir,
    exclude_directories: ['__pycache__'],
    exclude_files: ['*.pyc'],
  )
endforeach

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
    'build-assets',
    'com.github.allaeddineomc.webstudio.desktop',
  ),
  install_dir: join_paths(get_option('datadir'), 'applications'),
)
install_data(
  join_paths(
    app_source,
    'build-assets',
    'com.github.allaeddineomc.webstudio.svg',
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
  join_paths(app_source, 'build-assets', 'COPYING'),
  install_dir: join_paths(package_dir, 'build-assets'),
)

# Packaging tools and system license directories expect the project license
# alongside the other installed files.
install_data(
  'COPYING',
  install_dir: join_paths(datadir, 'licenses', 'webstudio'),
)

conf = configuration_data()
conf.set('BINDIR', bindir)
conf.set('DATADIR', datadir)
configure_file(
  input: join_paths(app_source, 'build-assets', 'webstudio.in'),
  output: 'webstudio',
  configuration: conf,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)
