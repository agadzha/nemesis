"""Headless two-tab smoke test. From the repo root, run in separate terminals:

    python3 -m http.server 8000 --bind 127.0.0.1
    python3 tests/room_rematch.py http://127.0.0.1:8000

Requires Python Playwright with connect_over_cdp(no_defaults=True), its Chromium
browser (playwright install chromium), and access to the game's PeerJS service.
"""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def play_two_rounds(context, url):
    host = context.new_page()
    errors = []
    host.on("pageerror", lambda error: errors.append(str(error)))
    host.goto(url)
    host.locator("#friends").click()
    host.locator("#roomName").fill("Host")
    host.locator("#hostRoom").click()
    expect(host.locator("#roomLink")).to_be_visible(timeout=35_000)
    invite = host.locator("#roomLink").input_value()

    with context.expect_page() as opened:
        host.evaluate("url => window.open(url, '_blank')", invite)
    guest = opened.value
    guest.on("pageerror", lambda error: errors.append(str(error)))
    guest.locator("#roomName").fill("Guest")
    guest.locator("#joinRoom").click()
    for tab in (host, guest):
        expect(tab.locator("#roomRoster li")).to_have_count(2, timeout=35_000)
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
    guest.keyboard.press("r")
    expect(guest.locator("#roomDialog")).to_be_visible()
    expect(guest.locator("#roomRoster li")).to_have_count(2)
    host.bring_to_front()
    host.locator("#again").click()
    for tab in (host, guest):
        tab.wait_for_function("room.running && state === 'play' && hero.alive && elapsed < 10",
                              polling=100)
        assert tab.evaluate("firstConnection.open && firstConnection === "
                            "(room.host ? room.members[0].conn : room.conn)")
    assert guest.url == host.locator("#roomLink").input_value() == invite
    assert not errors, errors


def main(url):
    with sync_playwright() as playwright, playwright.chromium.launch(
        headless=True,
        channel="chromium",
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
        play_two_rounds(client.contexts[0], url)
        print("Two players finished the match and started a rematch on the original connection.")


if __name__ == "__main__":
    main(sys.argv[1])
