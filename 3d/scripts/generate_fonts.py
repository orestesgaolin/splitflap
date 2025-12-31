#!/usr/bin/env python3

#   Copyright 2020 Scott Bezek and the splitflap contributors
#
#   Licensed under the Apache License, Version 2.0 (the "License");
#   you may not use this file except in compliance with the License.
#   You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#   Unless required by applicable law or agreed to in writing, software
#   distributed under the License is distributed on an "AS IS" BASIS,
#   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and
#   limitations under the License.


from __future__ import division
from __future__ import print_function

import argparse
import logging
import math
import os
import re
import subprocess
import sys

from svg_processor import SvgProcessor
from projection_renderer import Renderer

script_dir = os.path.dirname(os.path.abspath(__file__))
source_parts_dir = os.path.dirname(script_dir)
repo_root = os.path.dirname(source_parts_dir)
sys.path.append(repo_root)

from util import (
    app_paths,
    inkscape,
    rev_info,
)

_MODES = {
    'double-sided': 0,
    'front-back': 1,
    'full-font': 2,
    'side-by-side': 3,
}

_CHAR_LIST_PATTERN = re.compile(r'character_list\s*=\s*"([^"]*)"')


def _load_character_list(text_argument):
    if text_argument is not None:
        return text_argument

    characters_path = os.path.join(source_parts_dir, 'flap_characters.scad')
    with open(characters_path, 'r') as char_file:
        match = _CHAR_LIST_PATTERN.search(char_file.read())

    if not match:
        raise RuntimeError('Unable to parse character_list from flap_characters.scad')

    return match.group(1)


def _output_file_name(page_index, total_pages):
    if total_pages > 1:
        return 'combined_page%02d.svg' % (page_index + 1)
    return 'combined.svg'


def _paginated_start_rows(total_characters, columns, rows_per_page, start_row_offset):
    if columns <= 0:
        raise RuntimeError('--columns must be greater than zero when splitting pages')
    if rows_per_page <= 0:
        raise RuntimeError('--row-count must be greater than zero when splitting pages')

    remaining_characters = max(total_characters - start_row_offset * columns, 0)
    total_rows = int(math.ceil(float(remaining_characters) / columns)) if remaining_characters else 0

    return [start_row_offset + row for row in range(0, total_rows, rows_per_page)]

def render(extra_variables, skip_optimize, output_directory, render_raster, invert_colors, output_file_name='combined.svg', clean_output=True):
    renderer = Renderer(os.path.join(source_parts_dir, 'font_generator.scad'), output_directory, extra_variables)
    if clean_output:
        renderer.clean()
    else:
        os.makedirs(output_directory, exist_ok=True)

    svg_output, _ = renderer.render_svgs(panelize_quantity = 1, output_file_name=output_file_name)

    processor = SvgProcessor(svg_output)

    if not skip_optimize:
        logging.info('Removing redundant lines')
        processor.remove_redundant_lines()

    # Apply optional color inversion before writing the final SVG
    if invert_colors:
        logging.info('Applying inverted colors (black background, white letters, blue cut lines)')
        processor.apply_invert_colors_style()

    processor.write(svg_output)
    logging.info('\n\n\nDone rendering to SVG: ' + svg_output)

    if render_raster:
        # Export to png
        logging.info('Generating raster preview')
        raster_png = os.path.join(output_directory, os.path.splitext(output_file_name)[0] + '.png')

        logging.info('Export PNG')
        subprocess.check_call([
            app_paths.get('inkscape'),
            '--export-width=1080',
            '--export-background=white',
        ] + inkscape.export_png(raster_png) + [
            svg_output,
        ])


if __name__ == '__main__':
    logging.basicConfig(level=logging.DEBUG)

    parser = argparse.ArgumentParser()

    parser.add_argument('--mode', choices=_MODES.keys(), required=True)
    parser.add_argument('--render-raster', action='store_true', help='Render raster PNG from the output SVG (requires '
                                                                     'Inkscape)')

    parser.add_argument('-f', '--font', type=str, help='Name of font preset to use - see flap_fonts.scad')
    parser.add_argument('-t', '--text', type=str, help='String of text to generate')

    parser.add_argument('--columns', type=int, help='Number of columns')
    parser.add_argument('--start-row', type=int, help='The starting row to render, 0-indexed')
    parser.add_argument('--row-count', type=int, help='Number of rows to render')
    parser.add_argument('--split-pages', action='store_true', help='Render multiple files by paging through the character set using columns and row-count')

    parser.add_argument('--spacing-x', type=float, help='Horizontal gap between flaps')
    parser.add_argument('--spacing-y', type=float, help='Vertical gap between flaps')

    parser.add_argument('--no-comp', action='store_true', default=False, help='Don\'t compensate for the gap between top and bottom flaps')
    parser.add_argument('--alignment', action='store_true', help='Render alignment markers for registration when printing onto flaps')

    parser.add_argument('--bleed', type=float, help='Bleed amount for letters, in mm')
    parser.add_argument('--kerf', type=float, help='Override kerf_width value')
    parser.add_argument('--fill', action='store_true', help='Fill the text solid (disables optimization)')
    parser.add_argument('--skip-optimize', action='store_true', help='Don\'t remove redundant/overlapping cut lines')
    parser.add_argument('--vertical-keepout-clip', action='store_true', help='Clip letters that violate vertical keepout zones')
    parser.add_argument('--invert-colors', action='store_true', help='Render letters white on a black background')

    args = parser.parse_args()

    character_list = _load_character_list(args.text)
    total_characters = len(character_list)

    extra_variables = {
        'render_revision': rev_info.git_short_rev(),
        'render_date': rev_info.current_date(),
        'letter_gap_comp' : not args.no_comp,
    }
    if args.font is not None:
        extra_variables['font_preset'] = args.font
    if args.text is not None:
        extra_variables['character_list'] = args.text

    if args.start_row is not None:
        extra_variables['start_row'] = args.start_row
    if args.row_count is not None:
        extra_variables['row_count'] = args.row_count
    if args.columns is not None:
        extra_variables['num_columns'] = args.columns

    if args.spacing_x is not None:
        extra_variables['spacing_x'] = args.spacing_x
    if args.spacing_y is not None:
        extra_variables['spacing_y'] = args.spacing_y

    if args.kerf is not None:
        extra_variables['kerf_width'] = args.kerf
    if args.fill:
        extra_variables['render_fill'] = True
        args.skip_optimize = True
    if args.bleed is not None:
        extra_variables['bleed'] = args.bleed

    if args.vertical_keepout_clip:
        extra_variables['vertical_keepout_mode'] = 2

    if args.invert_colors:
        extra_variables['invert_colors'] = True

    if args.split_pages:
        if args.columns is None:
            raise RuntimeError('--columns is required when using --split-pages')
        if args.row_count is None:
            raise RuntimeError('--row-count is required when using --split-pages')

        start_row_offset = args.start_row if args.start_row is not None else 0

        page_start_rows = _paginated_start_rows(total_characters, args.columns, args.row_count, start_row_offset)
        if len(page_start_rows) == 0:
            raise RuntimeError('No pages to render; check start-row/columns combination')

        total_pages = len(page_start_rows)
        rows_per_page = args.row_count
    else:
        page_start_rows = [args.start_row] if args.start_row is not None else [None]
        total_pages = 1
        rows_per_page = args.row_count

    fonts_directory = os.path.join(source_parts_dir, 'build', 'fonts')

    extra_variables['layout_mode'] = _MODES[args.mode]

    if args.mode in ['double-sided', 'front-back']:
        base_variables = extra_variables.copy()
        base_variables['render_alignment_marks'] = args.alignment

        for page_index, start_row_value in enumerate(page_start_rows):
            output_name = _output_file_name(page_index, total_pages)

            front_variables = base_variables.copy()
            if start_row_value is not None:
                front_variables['start_row'] = start_row_value
            if rows_per_page is not None:
                front_variables['row_count'] = rows_per_page
            front_variables['only_side'] = 1
            front_variables['flip_entire_layout'] = False
            front_variables['flip_individual_flaps'] = False

            render(front_variables, args.skip_optimize, os.path.join(fonts_directory, 'front'), args.render_raster, args.invert_colors, output_file_name=output_name, clean_output=page_index == 0)

            back_variables = base_variables.copy()
            if start_row_value is not None:
                back_variables['start_row'] = start_row_value
            if rows_per_page is not None:
                back_variables['row_count'] = rows_per_page
            back_variables['only_side'] = 2

            if args.mode == 'double-sided':
                back_variables['flip_entire_layout'] = True
                back_variables['flip_individual_flaps'] = False
            elif args.mode == 'front-back':
                back_variables['flip_entire_layout'] = False
                back_variables['flip_individual_flaps'] = True

            render(back_variables, args.skip_optimize, os.path.join(fonts_directory, 'back'), args.render_raster, args.invert_colors, output_file_name=output_name, clean_output=page_index == 0)
    else:
        if args.alignment:
            raise RuntimeError('Alignment markers are only compatible with double-sided rendering')

        base_variables = extra_variables.copy()
        base_variables['only_side'] = 1
        base_variables['flip_entire_layout'] = False

        for page_index, start_row_value in enumerate(page_start_rows):
            output_name = _output_file_name(page_index, total_pages)

            page_variables = base_variables.copy()
            if start_row_value is not None:
                page_variables['start_row'] = start_row_value
            if rows_per_page is not None:
                page_variables['row_count'] = rows_per_page

            render(page_variables, args.skip_optimize, fonts_directory, args.render_raster, args.invert_colors, output_file_name=output_name, clean_output=page_index == 0)
