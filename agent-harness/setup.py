#!/usr/bin/env python3
"""setup.py for cli-anything-m1tune.

Install with: pip install -e .
"""

from setuptools import find_namespace_packages, setup

with open("cli_anything/m1tune/README.md", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-m1tune",
    version="0.2.0",
    description="Agent-native CLI for MoTeC M1 Tune (COM API) with offline .m1pkg inspection",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/pesinato/motec_cli",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "prompt-toolkit>=3.0.0",
        "comtypes>=1.2.0; sys_platform == 'win32'",
        "pywinauto>=0.6.8; sys_platform == 'win32'",
    ],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-m1tune=cli_anything.m1tune.m1tune_cli:main",
        ],
    },
    package_data={"cli_anything.m1tune": ["skills/*.md"]},
    include_package_data=True,
    zip_safe=False,
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: Microsoft :: Windows",
        "Environment :: Console",
    ],
)
