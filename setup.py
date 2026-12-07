#!/usr/bin/env python3
"""Install Autoposter on Python 3.10+, including older pip installations."""

from setuptools import find_packages, setup

setup(
    name="autoposter",
    version="0.1.0",
    description="Approval-first social publishing queue with per-network feedback loops",
    python_requires=">=3.10",
    install_requires=["certifi"],
    packages=find_packages(),
    entry_points={"console_scripts": ["autoposter=autoposter.__main__:main"]},
)
