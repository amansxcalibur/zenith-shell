import os
import time

from installer.commands.steps import (
    step_fonts,
    step_bootstrap,
    step_launchers,
    step_python_env,
    step_completions,
    is_legacy_install,
    move_legacy_install,
    is_launcher_outdated,
)
from installer.paths import (
    BIN_DIR,
    LOG_FILE,
    SHELL_NAME,
    INSTALL_DIR,
    ORIGINAL_PATH,
    LEGACY_INSTALL_DIR,
    ZSH_COMPLETION_DIR,
)
from installer.state import load_state, save_state, update_state
from installer.system import (
    have,
    venv_ok,
    ensure_sudo,
    InstallError,
    restart_shell,
    shell_running,
)
from installer.ui import (
    BLUE,
    BOLD,
    DIM,
    NC,
    OPTS,
    RED,
    SYM,
    YELLOW,
    confirm,
    fmt_time,
    info,
    ok,
    panel,
    set_total,
    step,
    warn,
)
from installer.wm import report_keybinding_conflicts, resolve_wms

from wm.legacy import has_legacy_config
from wm.detect import has_autostart, needs_sync


LOGO = r"""
 /$$$$$$$$ /$$$$$$$$ /$$   /$$ /$$$$$$ /$$$$$$$$ /$$   /$$
|_____ $$ | $$_____/| $$$ | $$|_  $$_/|__  $$__/| $$  | $$
     /$$/ | $$      | $$$$| $$  | $$     | $$   | $$  | $$
    /$$/  | $$$$$   | $$ $$ $$  | $$     | $$   | $$$$$$$$
   /$$/   | $$__/   | $$  $$$$  | $$     | $$   | $$__  $$
  /$$/    | $$      | $$\  $$$  | $$     | $$   | $$  | $$
 /$$$$$$$$| $$$$$$$$| $$ \  $$ /$$$$$$   | $$   | $$  | $$
|________/|________/|__/  \__/|______/   |__/   |__/  |__/
"""


def report_problems(problems) -> None:
    lines = []
    for problem in problems:
        lines.append(f"{RED}{SYM['err']}{NC} {problem.msg}")
        lines += [f"    {DIM}{hint}{NC}" for hint in problem.hint.splitlines()]
    plural = "" if len(problems) == 1 else "s"
    panel(
        f"{len(problems)} problem{plural} found. Nothing was installed",
        lines,
        RED,
    )


def preflight_stage(backend, plan, command):
    step("Pre-flight checks")
    if plan.needs_work and not OPTS.dry_run:
        ensure_sudo()
        backend.prepare()
    problems = backend.preflight(plan, command)

    fixable = [p for p in problems if p.fix]
    if fixable and not OPTS.dry_run:
        lines = [f"{SYM['dot']} {p.msg}" for p in fixable] + [""]
        lines += [f"{SYM['dot']} will {p.fix_desc}" for p in fixable]
        panel("Missing prerequisites", lines, YELLOW)
        if confirm("Install them now?"):
            for problem in fixable:
                problem.fix()
            plan = backend.plan(plan.wms)
            problems = backend.preflight(plan, command)

    if OPTS.dry_run:
        for problem in fixable:
            info(f"Would offer to {problem.fix_desc}.")
        problems = [p for p in problems if not p.fix]

    if problems:
        report_problems(problems)
        raise SystemExit(1)
    ok("All checks passed.")
    return plan


def show_plan(plan, backend, configure: list[str], is_moving: bool) -> None:
    present = len(plan.pkgs) - len(plan.missing_pkgs)
    lines = [
        f"Distro     : {backend.pretty}",
        f"WM(s)      : {', '.join(plan.wms)}",
        f"Packages   : {len(plan.missing_pkgs)} to install ({present} already present)",
    ]
    if plan.missing_pkgs:
        # panel() wraps long lists
        lines.append(f"{DIM}{' ' * 13}{' '.join(plan.missing_pkgs)}{NC}")
    for pkg, rival in plan.skipped.items():
        lines.append(f"Skipped    : {pkg} ({rival} is installed)")
    if plan.tools:
        lines.append(f"Build      : {', '.join(t.name for t in plan.tools)}")
    if configure:
        lines.append(f"Configure  : {', '.join(configure)}")
    if is_moving:
        lines.append(f"Move       : {LEGACY_INSTALL_DIR} -> {INSTALL_DIR}")
    lines += backend.plan_notes(plan)
    panel("Plan", lines)


def notices(plan) -> None:
    if "x11" in plan.features:
        lines = [
            # copy it, the checkout can move
            f"Example config to copy: {INSTALL_DIR}/config/picom",
            (
                "Needs upstream picom v12+; older or distro-patched builds using legacy syntax "
                "may warn or lose effects: https://github.com/yshui/picom"
            ),
            "",
            (
                "Without picom, screen corners and pill edges are drawn without anti-aliasing, "
                "so curves look jagged."
            ),
        ]
        if not have("picom"):
            lines += [
                "",
                "Picom is not installed, so compositor effects are disabled by default.",
            ]
        panel("Picom (compositor)", lines, YELLOW)
    if str(BIN_DIR) not in ORIGINAL_PATH.split(":"):
        panel(
            "Action required",
            [
                f"{BIN_DIR} is not in your PATH. Add to ~/.bashrc / ~/.zshrc:",
                "",
                '  export PATH="$HOME/.local/bin:$PATH"',
            ],
            YELLOW,
        )
    if os.environ.get("SHELL", "").endswith("zsh") and str(
        ZSH_COMPLETION_DIR
    ) not in os.environ.get("FPATH", ""):
        panel(
            "Tab completion in zsh",
            [
                "Add this to ~/.zshrc, before compinit runs:",
                "",
                f"  fpath=({ZSH_COMPLETION_DIR} $fpath)",
            ],
            YELLOW,
        )


def cmd_install_or_sync(args, backend, command: str) -> int:
    """install, sync and the second half of update share one flow: plan -> pre-flight -> steps."""
    started = time.time()
    is_moving = is_legacy_install()
    if not is_moving and command in ("sync", "update") and not INSTALL_DIR.exists():
        raise InstallError(
            "Zenith Shell is not installed yet. Run `install.sh` first."
        )

    wms = resolve_wms(args.wm)
    if not wms:
        raise InstallError(
            "Could not detect i3, sway, Hyprland or niri. "
            "Re-run with --wm i3|sway|hyprland|niri|all."
        )

    if command == "install":
        print(f"{BLUE}{LOGO}{NC}", end="")
    suffix = " (dry run)" if args.dry_run else ""
    panel(
        f"Zenith Shell: {command}{suffix}",
        [
            f"Distro  : {backend.pretty}",
            f"WM(s)   : {', '.join(wms)}",
            f"Log     : {LOG_FILE}",
        ],
    )

    plan = backend.plan(wms)
    # sync only targets WMs that lack our hook or still have conf.d leftovers
    targets = (
        [wm for wm in wms if needs_sync(wm)]
        if command == "sync"
        else wms
    )
    # Without the WM there is no system config to start from, and a config holding only
    # our lines would later hide its defaults ($mod, font, basic keybindings).
    configure = [wm for wm in targets if have(wm)]
    not_installed = [wm for wm in targets if not have(wm)]
    steps = []
    # steps get the plan pre-flight settles on, not this one
    if plan.missing_pkgs:
        steps.append(("Installing system packages", backend.install_packages))
    if plan.tools:
        steps.append(("Building tools from source", backend.install_tools))
    if command in ("install", "update"):
        steps += [
            (
                "Python environment",
                lambda _: step_python_env(backend, upgrade_pip=command == "install"),
            ),
            ("Fonts", lambda _: step_fonts()),
            ("Launcher", lambda _: step_launchers()),
            ("Tab completion", lambda _: step_completions()),
        ]
    else:
        if configure and not venv_ok():  # bootstrap runs inside the virtualenv
            steps.append(("Python environment", lambda _: step_python_env(backend)))
        if is_launcher_outdated():
            steps.append(("Launcher", lambda _: step_launchers()))
    editable = get_editable_wms(command, configure)
    if configure:
        steps.append(
            (
                "Window manager config",
                lambda _: step_bootstrap(configure, editable_wms=editable),
            )
        )

    set_total(len(steps) + 1)
    plan = preflight_stage(backend, plan, command)
    show_plan(plan, backend, configure, is_moving)
    for wm in not_installed:
        warn(
            f"{wm} is not installed, so its config was skipped. Install it, then run: zenith-shell setup sync --wm {wm}"
        )
    for wm in configure:
        if wm not in editable and not has_autostart(wm):
            warn(
                f"Your {wm} config doesn't load Zenith's config. To fix it, run: zenith-shell setup sync --wm {wm}"
            )

    if command == "sync" and not (plan.needs_work or configure or is_moving):
        save_state(wms, backend.name)
        ok(f"Everything for {'+'.join(wms)} is already installed.")
        return report_keybinding_conflicts(wms)
    if args.dry_run:
        info("Dry run: nothing was changed.")
        return 0
    if command == "install" and shell_running():
        warn(
            "Zenith Shell is running. A full install replaces its code and Python packages, so "
            "restart it afterwards: zenith-shell restart"
        )
    # update already asked before pulling
    if command != "update" and not confirm("Continue?"):
        info("Aborted.")
        return 1
    if is_moving:
        # re-runs from the new place, they already said yes
        move_legacy_install("--after-pull" if command == "update" else "--yes")

    for title, fn in steps:
        step(title)
        fn(plan)

    save_state(
        wms,
        backend.name,
        packages=plan.missing_pkgs,
        tools=[t.name for t in plan.tools],
    )
    print()
    ok(f"Done in {fmt_time(time.time() - started)}")
    if command == "update":
        state = load_state()
        if state.get("pending_update"):
            ok(f"Updated {state.get('update_from', '?')} -> {state.get('update_to', '?')}")
        update_state(pending_update=None)
    if command == "install":
        print(f"To start, run: {BOLD}zenith-shell{NC}, or restart your session.")
    if load_state().get("moved"):
        # the running shell lost its files, can't even lock the screen
        if shell_running() and restart_shell(BIN_DIR / SHELL_NAME):
            ok("Restarted Zenith Shell from its new place.")
        elif shell_running():
            warn(
                "The running Zenith Shell lost its files, locking the screen may not work "
                f"until you restart it: {BOLD}zenith-shell restart{NC}"
            )
        update_state(moved=None)
    elif shell_running():
        info(
            f"Zenith Shell is still running the old components. Apply the changes with: {BOLD}zenith-shell restart{NC}"
        )
    if command != "update":
        notices(plan)
        info(f"Switched window manager later? Run: {BOLD}zenith-shell setup sync{NC}")
    return report_keybinding_conflicts(wms)


def get_editable_wms(command: str, wms: list[str]) -> list[str]:
    if command in ("install", "sync"):
        return wms
    # update leaves their config alone, but clears out what old installs left in it
    return [wm for wm in wms if has_legacy_config(wm)]
