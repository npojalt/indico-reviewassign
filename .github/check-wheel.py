#!/usr/bin/env python3
# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""Check the built wheel actually contains the files the plugin needs at runtime.

Templates and migrations are package data. Nothing imports them, so nothing
fails at install time if the packaging config stops including them -- the
plugin loads and its pages 500 on a missing template. Every template in the
source tree must be in the wheel, and every translation catalogue compiled:
a missing .mo is silent -- the plugin just shows English.
"""
import sys
import zipfile
from pathlib import Path


PACKAGE = 'indico_reviewassign'

#: Every migration, whatever it is called.
REQUIRED_PREFIXES = (f'{PACKAGE}/migrations/',)

#: Things that have no business being installed on a site.
FORBIDDEN_PREFIXES = ('tests/', 'scripts/')


def main() -> int:
    wheels = sorted(Path('dist').glob('*.whl'))
    if len(wheels) != 1:
        print(f'expected exactly one wheel in dist/, found {[w.name for w in wheels]}')
        return 1

    names = set(zipfile.ZipFile(wheels[0]).namelist())
    required = sorted(str(p) for p in Path(PACKAGE, 'templates').rglob('*') if p.is_file())
    if not any(Path(PACKAGE, 'translations').glob('*/LC_MESSAGES/*.po')):
        print('no translation catalogues found in the source tree')
        return 1
    problems = [f'missing: {name}' for name in required if name not in names]
    for po in sorted(Path(PACKAGE, 'translations').glob('*/LC_MESSAGES/*.po')):
        mo = str(po.with_suffix('.mo'))
        if mo not in names:
            problems.append(f'missing compiled catalogue: {mo}')

    for prefix in REQUIRED_PREFIXES:
        found = sum(1 for name in names if name.startswith(prefix) and name.endswith('.py'))
        if not found:
            problems.append(f'no files under {prefix}')

    problems += [f'should not be packaged: {name}' for name in sorted(names)
                 if name.startswith(FORBIDDEN_PREFIXES)]

    print(f'{wheels[0].name}: {len(names)} entries')
    for problem in problems:
        print(f'  {problem}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
