from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


OUTPUT_PATH = Path(__file__).with_name("smart_dispute_chain_length.png")
COLORS = ("#3773B8", "#FF8C0A", "#D8423F")
LEGEND_LABELS = ("Accuracy", "Path / chain error", "End / execution error")
PANELS = [
    (
        "Short (2–4)",
        20,
        [
            ("Haiku 4.5", "Baseline", 60, (12, 10, 38)),
            ("Haiku 4.5", "AgentFlow", 60, (49, 4, 7)),
            ("Sonnet 5", "Baseline", 60, (33, 15, 12)),
            ("Sonnet 5", "AgentFlow", 60, (59, 1, 0)),
        ],
    ),
    (
        "Medium (5–7)",
        5,
        [
            ("Haiku 4.5", "Baseline", 15, (1, 2, 12)),
            ("Haiku 4.5", "AgentFlow", 15, (12, 0, 3)),
            ("Sonnet 5", "Baseline", 15, (5, 4, 6)),
            ("Sonnet 5", "AgentFlow", 15, (15, 0, 0)),
        ],
    ),
    (
        "Long (11–15)",
        10,
        [
            ("Haiku 4.5", "Baseline", 30, (0, 5, 25)),
            ("Haiku 4.5", "AgentFlow", 30, (13, 0, 17)),
            ("Sonnet 5", "Baseline", 30, (4, 14, 12)),
            ("Sonnet 5", "AgentFlow", 30, (18, 1, 11)),
        ],
    ),
]


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Load a standard Windows font."""
    name = "arialbd.ttf" if bold else "arial.ttf"
    return ImageFont.truetype(str(Path("C:/Windows/Fonts") / name), size)


def centered(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    text_font: ImageFont.FreeTypeFont,
    fill: str,
) -> None:
    """Draw text centered on x."""
    box = draw.textbbox((0, 0), text, font=text_font)
    draw.text((x - (box[2] - box[0]) / 2, y), text, font=text_font, fill=fill)


def dashed_line(
    draw: ImageDraw.ImageDraw,
    x1: int,
    x2: int,
    y: int,
    fill: str,
) -> None:
    """Draw a horizontal dashed line."""
    for x in range(x1, x2, 14):
        draw.line((x, y, min(x + 7, x2), y), fill=fill, width=2)


def main() -> None:
    """Render the Smart Dispute outcome-composition figure."""
    width, height = 2048, 800
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    foreground = "#161616"
    grid = "#B8C1CD"
    axis = "#333333"
    panel_font = font(27)
    axis_font = font(20)
    value_font = font(20, bold=True)
    legend_font = font(22)

    plot_top, plot_bottom = 82, 580
    panel_lefts = (108, 775, 1442)
    panel_width = 590
    bar_width = 105
    # Baseline and AgentFlow form tight pairs; the gap separates the two models.
    bar_offsets = (40, 157, 330, 447)

    for panel_index, (title, cases_per_run, rows) in enumerate(PANELS):
        panel_left = panel_lefts[panel_index]
        panel_right = panel_left + panel_width
        centered(draw, panel_left + panel_width / 2, 14, title, panel_font, foreground)
        centered(
            draw,
            panel_left + panel_width / 2,
            46,
            f"n={cases_per_run} cases per run",
            panel_font,
            foreground,
        )

        for tick in range(0, 101, 20):
            y = round(plot_bottom - tick / 100 * (plot_bottom - plot_top))
            dashed_line(draw, panel_left, panel_right, y, grid)
            if panel_index == 0:
                label = f"{tick}%"
                box = draw.textbbox((0, 0), label, font=axis_font)
                draw.text(
                    (panel_left - (box[2] - box[0]) - 14, y - 11),
                    label,
                    font=axis_font,
                    fill=axis,
                )

        draw.line((panel_left, plot_top, panel_left, plot_bottom), fill=axis, width=2)
        draw.line((panel_left, plot_bottom, panel_right, plot_bottom), fill=axis, width=2)

        for offset, (model, method, total, counts) in zip(bar_offsets, rows):
            if sum(counts) != total:
                raise ValueError(f"Counts do not sum to total for {model} / {method}")
            x1 = panel_left + offset
            x2 = x1 + bar_width
            current_bottom = plot_bottom

            for color, count in zip(COLORS, counts):
                percentage = count / total * 100
                segment_height = percentage / 100 * (plot_bottom - plot_top)
                y1 = current_bottom - segment_height
                if count:
                    draw.rectangle(
                        (x1, round(y1), x2, round(current_bottom)),
                        fill=color,
                        outline="#8C4A3C" if color != COLORS[0] else "#285B91",
                        width=1,
                    )
                    if percentage >= 5:
                        label = f"{percentage:.0f}%"
                        box = draw.textbbox((0, 0), label, font=value_font)
                        draw.text(
                            (
                                x1 + (bar_width - (box[2] - box[0])) / 2,
                                y1 + segment_height / 2 - (box[3] - box[1]) / 2,
                            ),
                            label,
                            font=value_font,
                            fill="white",
                        )
                current_bottom = y1

            method_label = "STAGE" if method == "AgentFlow" else "Baseline"
            centered(draw, x1 + bar_width / 2, 594, method_label, axis_font, foreground)

        pair_centers = (
            panel_left + (bar_offsets[0] + bar_offsets[1] + bar_width) / 2,
            panel_left + (bar_offsets[2] + bar_offsets[3] + bar_width) / 2,
        )
        pair_bounds = (
            (panel_left + bar_offsets[0], panel_left + bar_offsets[1] + bar_width),
            (panel_left + bar_offsets[2], panel_left + bar_offsets[3] + bar_width),
        )
        for pair_center, (pair_left, pair_right), model in zip(
            pair_centers,
            pair_bounds,
            ("Haiku 4.5", "Sonnet 5"),
        ):
            draw.line((pair_left, 625, pair_right, 625), fill="#9A9A9A", width=1)
            centered(draw, pair_center, 632, model, axis_font, foreground)

    label_text = "Percentage of outcomes"
    label_box = draw.textbbox((0, 0), label_text, font=axis_font)
    label_size = (label_box[2] - label_box[0], label_box[3] - label_box[1])
    vertical_label = Image.new("RGBA", label_size, (255, 255, 255, 0))
    vertical_draw = ImageDraw.Draw(vertical_label)
    vertical_draw.text(
        (-label_box[0], -label_box[1]),
        label_text,
        font=axis_font,
        fill=foreground,
    )
    rotated_label = vertical_label.rotate(90, expand=True)
    label_y = round((plot_top + plot_bottom - rotated_label.height) / 2)
    image.paste(rotated_label, (15, label_y), rotated_label)

    legend_y = 690
    for start, label, color in zip((650, 900, 1210), LEGEND_LABELS, COLORS):
        draw.rectangle((start, legend_y, start + 40, legend_y + 18), fill=color)
        draw.text((start + 56, legend_y - 5), label, font=legend_font, fill=foreground)

    image.save(OUTPUT_PATH, dpi=(180, 180))


if __name__ == "__main__":
    main()
