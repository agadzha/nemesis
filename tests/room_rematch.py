"""Headless two-tab smoke test. From the repo root, run in separate terminals:

    python3 -m http.server 8000 --bind 127.0.0.1
    python3 tests/room_rematch.py http://127.0.0.1:8000

Requires Python Playwright with connect_over_cdp(no_defaults=True), Google Chrome,
and access to the game's PeerJS service.
"""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def join_guest(host, invite):
    with host.expect_popup() as opened:
        host.evaluate("url => window.open(url, '_blank')", invite)
    guest = opened.value
    guest.locator("#roomName").fill("Guest")
    guest.locator("#joinRoom").click()
    return guest


def expect_roster(tab, names):
    roster = tab.get_by_role("list", name="Игроки")
    expect(roster).to_be_visible(timeout=35_000)
    rows = roster.get_by_role("listitem")
    expect(rows).to_have_count(len(names), timeout=35_000)
    expect(rows).to_contain_text(names)


def finish_first_match(context, url):
    host = context.new_page()
    host.goto(url)
    host.locator("#friends").click()
    host.locator("#roomName").fill("Host")
    host.locator("#hostRoom").click()
    expect(host.locator("#roomLink")).to_be_visible(timeout=35_000)
    invite = host.locator("#roomLink").input_value()

    guest = join_guest(host, invite)
    for tab in (host, guest):
        expect_roster(tab, ["Host", "Guest"])
        tab.evaluate("window.firstConnection = room.host ? room.members[0].conn : room.conn")

    host.bring_to_front()
    host.locator("#launchRoom").click()
    host.keyboard.down("Space")
    host.wait_for_function("hero.firedAt >= 0")
    host.keyboard.up("Space")
    guest.bring_to_front()
    expect(guest.locator("#hud")).to_be_visible()
    assert host.evaluate("document.hidden"), "The host must be in a background tab"
    guest.keyboard.down("Space")
    guest.wait_for_function("hero.name === 'Guest' && hero.firedAt >= 0", timeout=10_000)
    guest.keyboard.up("Space")

    # Let the arena reach its own end condition with the guest tab active.
    expect(guest.locator("#result")).to_be_visible(timeout=200_000)
    expect(host.locator("#result")).to_be_visible()
    assert host.evaluate("actors.filter(fighter => fighter.alive).length <= 1")
    return host, guest, invite


def expect_rematch(host, guest, invite):
    for tab in (host, guest):
        expect(tab.locator("#hud")).to_be_visible()
        expect(tab.locator("#result")).to_be_hidden()
        tab.wait_for_function("room.running && state === 'play' && hero.alive && elapsed < 10",
                              polling=100)
    assert guest.url == host.locator("#roomLink").input_value() == invite


def guest_stays(host, guest, invite):
    guest.keyboard.press("r")
    expect(guest.locator("#roomDialog")).to_be_visible()
    expect(guest.locator("#roomRoster li")).to_have_count(2)
    host.bring_to_front()
    host.locator("#again").click()
    expect_rematch(host, guest, invite)
    for tab in (host, guest):
        assert tab.evaluate("firstConnection.open && firstConnection === "
                            "(room.host ? room.members[0].conn : room.conn)")


def guest_rejoins(host, guest, invite):
    guest.close()
    expect(host.get_by_role("log")).to_contain_text("Guest вышел из комнаты", timeout=35_000)
    expect_roster(host, ["Host"])

    guest = join_guest(host, invite)
    for tab in (host, guest):
        expect_roster(tab, ["Host", "Guest"])
    guest_id = guest.evaluate("room.peer.id")
    host.bring_to_front()
    host.keyboard.press("r")
    expect_rematch(host, guest, invite)

    slot = guest.evaluate("room.slot")
    assert host.evaluate("slot => room.members.find(m => m.slot === slot).conn.peer", slot) == guest_id
    assert host.evaluate("slot => (actors[slot].firedAt ?? -1) < 0", slot)
    guest.bring_to_front()
    guest.keyboard.down("Space")
    try:
        guest.wait_for_function("hero.name === 'Guest' && hero.firedAt >= 0", timeout=10_000)
    finally:
        guest.keyboard.up("Space")
    shot = guest.evaluate("hero.firedAt")
    host.wait_for_function("([slot, shot]) => actors[slot].name === 'Guest' && actors[slot].firedAt >= shot",
                           arg=[slot, shot], polling=100, timeout=10_000)


def run_scenario(url, scenario):
    with sync_playwright() as playwright, playwright.chromium.launch(
        headless=True,
        channel="chrome",
        args=["--enable-automation", "--remote-debugging-port=0"],
        ignore_default_args=["--disable-background-timer-throttling",
                             "--disable-renderer-backgrounding",
                             "--disable-backgrounding-occluded-windows"],
    ) as browser:
        # Attach without focus emulation so switching virtual tabs actually hides the host.
        session = browser.new_browser_cdp_session()
        arguments = session.send("Browser.getBrowserCommandLine")["arguments"]
        profile = next(arg.split("=", 1)[1] for arg in arguments if arg.startswith("--user-data-dir="))
        port = (Path(profile) / "DevToolsActivePort").read_text().splitlines()[0]
        client = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", no_defaults=True)
        errors = []
        context = client.contexts[0]
        context.on("weberror", lambda event: errors.append(str(event.error)))
        scenario(*finish_first_match(context, url))
        assert not errors, errors
        print(f"PASS {scenario.__name__}")


if __name__ == "__main__":
    for scenario in (guest_stays, guest_rejoins):
        run_scenario(sys.argv[1], scenario)
