# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Path setup --------------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
import os
import sys

sys.path.insert(0, os.path.abspath('../'))

# import platestamper

# -- Project information -----------------------------------------------------

project = 'OMERO Microscope QC'
copyright = '2026 by James Grimshaw is licensed under CC BY 4.0'  # noqa: A001
author = 'James Grimshaw'


# -- General configuration ---------------------------------------------------
# -- General configuration

extensions = [
    'sphinx.ext.duration',
    'sphinx.ext.doctest',
    'sphinx.ext.autodoc',
    'sphinx.ext.autosummary',
    'sphinx.ext.intersphinx',
    'sphinx.ext.napoleon',
    'sphinx_automodapi.automodapi',
    'myst_parser',
    'sphinx_click',
]

source_suffix = {
    '.rst': 'restructuredtext',
    '.md': 'markdown',
}

# README sections are included into the docs; their headings start at ### under
# each page title, so allow the jump in heading level.
suppress_warnings = ['myst.header']

autosummary_generate = True

autodoc_default_options = {
    'members': True,
    'undoc-members': True,
    'inherited-members': True,
    'show-inheritance': True,
    'member-order': 'bysource',
}

# Include __init__ docs and class-level docs together when rendering classes.
autoclass_content = 'both'

# Read the API surface during docs builds without requiring the full runtime stack.
# click is deliberately not mocked as sphinx_click needs the real command objects.
autodoc_mock_imports = [
    'Ice',
    'imagej',
    'scyjava',
    'omero',
    'numpy',
    'xarray',
    'pandas',
    'networkx',
    'NanoImagingPack',
]

intersphinx_mapping = {
    'rtd': ('https://docs.readthedocs.io/en/stable/', None),
    'python': ('https://docs.python.org/3/', None),
    'sphinx': ('https://www.sphinx-doc.org/en/master/', None),
}
intersphinx_disabled_domains = ['std']

templates_path = ['_templates']

# -- Options for EPUB output
epub_show_urls = 'footnote'

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

# -- Options for HTML output -------------------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = 'sphinx_rtd_theme'

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
html_static_path = ['_static']
html_css_files = ['custom.css']
