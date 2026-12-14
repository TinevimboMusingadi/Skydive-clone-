from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium")
    page = b.new_page(viewport={"width": 1370, "height": 920})
    page.on("pageerror", lambda err: print(err, flush=True))
    page.goto("http://127.0.0.1:3000")
    page.wait_for_selector(".entry")
    assert page.inner_text("#status") == "Scripted demo"
    page.screenshot(path="/tmp/dashboard.png")
    for env in ("browser", "desktop", "desktop", "browser"):
        page.click("[data-env=" + env + "]")
        page.click("#go")
        page.wait_for_function(
            "document.querySelector('#phase').innerText==='Complete' && !token",
            timeout=8000,
        )
        print(env, "complete", flush=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    page.click("#go")
    page.wait_for_timeout(300)
    page.click("#go")
    page.wait_for_function(
        "document.querySelector('#phase').innerText==='Stopped' && !token", timeout=4000
    )
    page.click("#go")
    page.wait_for_function(
        "document.querySelector('#phase').innerText==='Complete' && !token",
        timeout=8000,
    )
    print("Stop and restart passed")
