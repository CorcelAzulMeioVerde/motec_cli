#!/usr/bin/env python3
"""setup.py for cli-anything-c1212.

Install with: pip install -e .
"""

from setuptools import find_namespace_packages, setup

with open("cli_anything/c1212/README.md", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-c1212",
    version="0.1.0",
    description="Agent-native CLI for the MoTeC C1212 dash: Dash Manager JSON export, offline file reader",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/CorcelAzulMeioVerde/motec_cli",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "prompt-toolkit>=3.0.0",
        "pywinauto>=0.6.8; sys_platform == 'win32'",
    ],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-c1212=cli_anything.c1212.c1212_cli:main",
        ],
    },
    package_data={"cli_anything.c1212": ["skills/*.md"]},
    include_package_data=True,
    zip_safe=False,
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: Microsoft :: Windows",
        "Environment :: Console",
    ],
)
