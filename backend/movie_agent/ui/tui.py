"""MovieBox-TUI — Sleek terminal interface for Movie Agent.

Inspired by mesamirh/MovieBox-Tui with Tokyo Night & Catppuccin theming,
pill tabs, structured metadata tables, and live pipeline status panels.
"""
from __future__ import annotations

from typing import Any
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.box import ROUNDED, DOUBLE, SIMPLE_HEAVY
from rich.align import Align
from rich.columns import Columns

console = Console()

# Theme palette (Tokyo Night / Catppuccin Mocha)
C_PRIMARY = "bold cyan"
C_ACCENT = "magenta"
C_SUCCESS = "bold green"
C_WARNING = "bold yellow"
C_DANGER = "bold red"
C_MUTED = "dim white"
C_HIGHLIGHT = "bold black on cyan"
C_BORDER = "bright_blue"


class MovieBoxTUI:
    """TUI presentation manager inspired by MovieBox-TUI."""

    def __init__(self, console_instance: Console | None = None) -> None:
        self.console = console_instance or console

    def clear(self) -> None:
        """Clear the terminal screen."""
        self.console.clear()

    def render_banner(self) -> None:
        """Render the sleek MovieLoad application banner."""
        banner_art = (
            r"   __  __            _      _                     _  " "\n"
            r"  |  \/  | _____   _(_) ___| |    ___   __ _   __| | " "\n"
            r"  | |\/| |/ _ \ \ / / |/ _ \ |   / _ \ / _` | / _` | " "\n"
            r"  | |  | | (_) \ V /| |  __/ |__| (_) | (_| || (_| | " "\n"
            r"  |_|  |_|\___/ \_/ |_|\___|_____\___/ \__,_| \__,_| "
        )
        title_text = Text(banner_art, style="bold cyan")

        subtitle = Text.assemble(
            ("⚡ MovieLoad AI Downloader", "bold yellow"),
            ("  •  ", "dim white"),
            ("Engine: ", "dim white"),
            ("aria2c", "bold green"),
            ("  •  ", "dim white"),
            ("Verification: ", "dim white"),
            ("Content-Byte Integrity", "bold magenta"),
            ("  •  ", "dim white"),
            ("Status: ", "dim white"),
            ("READY", "bold green"),
        )

        content = Text()
        content.append_text(title_text)
        content.append("\n")
        content.append_text(subtitle)

        panel = Panel(
            Align.center(content),
            border_style="bright_blue",
            box=ROUNDED,
            padding=(0, 2),
        )
        self.console.print(panel)

    def render_genre_bar(self, active_key: str, registry: dict[str, Any]) -> None:
        """Render pill-style genre navigation bar."""
        pills = []
        for key in sorted(registry.keys(), key=lambda x: int(x) if x.isdigit() else 99):
            cfg = registry[key]
            name = cfg["name"].split("(")[0].strip().upper()
            if key == active_key:
                pill = Text(f" ▶ [{key}] {name} ◀ ", style="bold black on bright_cyan")
            else:
                pill = Text(f" [{key}] {name} ", style="bold white on grey23")
            pills.append(pill)

        self.console.print(Align.center(Columns(pills, equal=False, padding=(0, 1))))
        self.console.print()

    def render_catalog(
        self,
        items: list[dict[str, Any]],
        genre_name: str,
        search_query: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        """Render a rounded metadata table for catalog items."""
        total_items = len(items)
        start_idx = (page - 1) * page_size
        end_idx = min(start_idx + page_size, total_items)
        page_items = items[start_idx:end_idx]

        title_desc = f"[bold white]{genre_name}[/bold white]"
        if search_query:
            title_desc += f"  •  Query: '[bold yellow]{search_query}[/bold yellow]'"
        title_desc += f"  •  Showing [cyan]{start_idx + 1}-{end_idx}[/cyan] of [cyan]{total_items}[/cyan]"

        table = Table(
            box=ROUNDED,
            border_style="bright_blue",
            header_style="bold bright_cyan",
            title=f"╭─ {title_desc} ─╮",
            title_style="bold cyan",
            expand=True,
            show_lines=False,
        )

        table.add_column("#", justify="right", style="bold cyan", width=4)
        table.add_column("Year", justify="center", style="yellow", width=6)
        table.add_column("Drama / Movie Title", style="bold white", ratio=3)
        table.add_column("Status / Format", style="green", width=22)
        table.add_column("Stream Path", justify="center", style="magenta", width=14)

        for i, item in enumerate(page_items, start=start_idx + 1):
            year = str(item.get("year") or "2026")
            title = str(item.get("title") or "Untitled")[:60]
            episodes = str(item.get("episodes") or "Complete Feature")[:20]

            # Stream type badge
            if item.get("media_url"):
                stream_type = "[bold green]Direct CDN[/bold green]"
            elif "ratedwap" in str(item.get("url") or ""):
                stream_type = "[cyan]Multi-Hop[/cyan]"
            elif "anizone" in str(item.get("url") or ""):
                stream_type = "[purple]Anime pahe[/purple]"
            elif "thenkiri" in str(item.get("url") or ""):
                stream_type = "[blue]Downloadwella[/blue]"
            else:
                stream_type = "[dim white]Standard[/dim white]"

            # Format formatting
            if "complete" in episodes.lower() or "feature" in episodes.lower():
                format_badge = f"[bold green]{episodes}[/bold green]"
            elif "ep" in episodes.lower():
                format_badge = f"[yellow]{episodes}[/yellow]"
            else:
                format_badge = f"[white]{episodes}[/white]"

            table.add_row(
                str(i),
                f"[{year}]",
                title,
                format_badge,
                stream_type,
            )

        self.console.print(table)
        return page_items

    def render_movie_card(self, item: dict[str, Any], folder_name: str) -> None:
        """Render a rich summary card for the movie about to be downloaded."""
        title = item.get("title", "Unknown Title")
        year = item.get("year", "2026")
        url = item.get("url", "")
        episodes = item.get("episodes", "Complete")
        genre = item.get("genre", "Media")

        card_content = Text()
        card_content.append("🎬 Title: ", style="bold cyan")
        card_content.append(f"{title}\n", style="bold white")
        card_content.append("📅 Year:  ", style="bold cyan")
        card_content.append(f"{year}   ", style="yellow")
        card_content.append("🏷️  Format: ", style="bold cyan")
        card_content.append(f"{episodes}   ", style="green")
        card_content.append("📂 Destination: ", style="bold cyan")
        card_content.append(f"./downloads/{folder_name}\n", style="bold magenta")
        card_content.append("🔗 Source: ", style="bold cyan")
        card_content.append(f"{url[:75]}...", style="dim white")

        self.console.print(
            Panel(
                card_content,
                title="[bold green]✓ Download Target Selected[/bold green]",
                border_style="green",
                box=ROUNDED,
            )
        )

    def render_pipeline_step(self, step_num: int, name: str, status: str, detail: str = "") -> None:
        """Render a single pipeline activity indicator."""
        status_icons = {
            "START": ("[bold yellow]⏳[/bold yellow]", "yellow"),
            "OK": ("[bold green]✓[/bold green]", "green"),
            "FAIL": ("[bold red]✗[/bold red]", "red"),
            "INFO": ("[bold cyan]ℹ[/bold cyan]", "cyan"),
            "WARN": ("[bold orange3]⚠[/bold orange3]", "orange3"),
        }
        icon, color = status_icons.get(status, ("[blue]•[/blue]", "blue"))
        msg = f"  {icon} [bold {color}]Step {step_num}: {name}[/bold {color}]"
        if detail:
            msg += f"  [dim white]→ {detail}[/dim white]"
        self.console.print(msg)

    def render_genre_menu(self, registry: dict[str, Any]) -> None:
        """Render a dedicated full-width genre selection screen."""
        table = Table(
            box=ROUNDED,
            border_style="bright_blue",
            header_style="bold bright_cyan",
            title="╭─ [bold white]Select Genre / Content Source[/bold white] ─╮",
            title_style="bold cyan",
            expand=True,
            show_lines=True,
        )
        table.add_column("Key", justify="center", style="bold cyan", width=6)
        table.add_column("Genre / Category", style="bold white", width=18)
        table.add_column("Primary Source", style="yellow", width=22)
        table.add_column("Description & Scope", style="dim white")

        genre_meta = {
            "1": ("KDRAMA", "Korean dramas, rom-coms, and television series"),
            "2": ("CDRAMA", "Chinese historical, martial arts & wuxia dramas"),
            "3": ("HOLLYWOOD", "Blockbusters, action, scifi, thriller & comedy"),
            "4": ("NOLLYWOOD", "Nigerian cinema, African drama & Nollywood features"),
            "5": ("ANIME", "Anime series, movies, OVA & seasonal animation"),
            "6": ("BOLLYWOOD", "Indian cinema, romance, action & Bollywood movies"),
            "7": ("CARTOON", "Western cartoons, animation movies, series & animated classics"),
        }

        for key in sorted(registry.keys(), key=lambda x: int(x) if x.isdigit() else 99):
            cfg = registry[key]
            meta = genre_meta.get(key, (cfg["name"].upper(), cfg.get("genre", "")))
            primary = cfg["primary"].replace("https://", "")
            table.add_row(
                f"[bold cyan]  [{key}]  [/bold cyan]",
                f"[bold green]{meta[0]}[/bold green]",
                f"[yellow]{primary}[/yellow]",
                meta[1],
            )

        self.console.print(table)

    def render_command_bar(self, total_items: int) -> None:
        """Render the bottom command and hotkey guide."""
        grid = Table.grid(expand=True, padding=(0, 1))
        grid.add_column(ratio=1)
        grid.add_column(ratio=2)

        grid.add_row(
            f" [bold yellow]Enter 1-{total_items}[/bold yellow]",
            "→ Resolve & download selected movie",
        )
        grid.add_row(
            " [bold cyan]Type 'g'[/bold cyan] [dim]or[/dim] [bold cyan]'g 1' - 'g 7'[/bold cyan]",
            "→ Change Genre category (e.g. 'g' opens menu, 'g 1' for KDrama)",
        )
        grid.add_row(
            " [bold green]Type 's'[/bold green] [dim]or[/dim] [bold green]'/'[/bold green]",
            "→ Search movie by title within this genre",
        )
        grid.add_row(
            " [bold magenta]Type 'd'[/bold magenta]",
            "→ Run system & source diagnostic (doctor)",
        )
        grid.add_row(
            " [bold red]Type 'q'[/bold red]",
            "→ Quit MovieLoad",
        )

        panel = Panel(
            grid,
            title="[bold bright_cyan]Controls & Commands[/bold bright_cyan]",
            border_style="bright_blue",
            box=ROUNDED,
            padding=(0, 1),
        )
        self.console.print(panel)


tui = MovieBoxTUI()
