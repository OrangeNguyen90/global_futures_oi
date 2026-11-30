"""Local browser smoke check. Read-only: never submits a collection or training form."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output-dir', default='.qa')
    parser.add_argument('--channel', default='chrome', help='Installed Chrome/Edge channel; no browser download')
    args = parser.parse_args()
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    errors, external_failures, checks = [], [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel, headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1080}, locale='vi-VN')
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('response', lambda response: errors.append(f'Local HTTP {response.status}: {response.url}')
                if response.url.startswith(args.base_url) and response.status >= 400 else None)
        page.on('requestfailed', lambda request: external_failures.append(request.url)
                if not request.url.startswith(args.base_url) else errors.append('Local request failed: ' + request.url))
        for route, heading in [('/', 'Tổng quan thị trường'), ('/analytics/', 'Phân tích OI và vị thế'),
                               ('/research/', 'Phòng nghiên cứu ML'), ('/intermarket/', 'Phân tích liên thị trường'),
                               ('/data-health/', 'Sức khỏe dữ liệu và nguồn')]:
            response = page.goto(args.base_url + route, wait_until='networkidle', timeout=30000)
            assert response.status == 200, (route, response.status)
            page.get_by_role('heading', name=heading, exact=True).wait_for()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), route + ': horizontal overflow'
            filename = (route.strip('/').replace('/', '-') or 'dashboard') + '.png'
            page.screenshot(path=str(output / filename))
            if route in ('/', '/analytics/') and page.locator('#oi-history-chart').count():
                assert page.locator('#oi-history-chart .main-svg').count(), route + ': chart not rendered'
            checks.append({'route': route, 'status': response.status, 'horizontal_overflow': False})
        page.goto(args.base_url + '/', wait_until='networkidle', timeout=30000)
        page.get_by_role('button', name='Chuyển giao diện sáng tối').click()
        assert page.evaluate("document.documentElement.dataset.theme === 'dark'")
        page.screenshot(path=str(output / 'dashboard-dark.png'))
        page.get_by_role('button', name='Chuyển giao diện sáng tối').click()
        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_function('document.documentElement.scrollWidth <= innerWidth', timeout=5000)
        page.screenshot(path=str(output / 'dashboard-mobile.png'))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile horizontal overflow'
        page.get_by_role('button', name='Mở menu điều hướng').click()
        page.get_by_role('link', name='Phòng nghiên cứu ML', exact=False).first.wait_for(state='visible')
        assert page.locator('#nav-toggle').get_attribute('aria-expanded') == 'true'
        page.keyboard.press('Escape')
        assert page.locator('#nav-toggle').get_attribute('aria-expanded') == 'false'
        page.goto(args.base_url + '/?market=__missing_fixture__', wait_until='networkidle', timeout=30000)
        page.get_by_role('heading', name='Chưa có dữ liệu phù hợp').wait_for()
        for route in ('/api/intermarket/', '/api/yield-curve/'):
            response = page.request.get(args.base_url + route)
            assert response.status == 200, (route, response.status)
            assert isinstance(response.json(), dict)
            checks.append({'route': route, 'status': response.status})
        page.set_viewport_size({'width': 1440, 'height': 1080})
        response = page.goto(args.base_url + '/admin/login/', wait_until='networkidle', timeout=30000)
        assert response.status == 200
        assert page.locator('#id_username').is_visible()
        page.screenshot(path=str(output / 'admin-login.png'))
        context.close()
        browser.close()
    result = {'checks': checks, 'dark_mode': True, 'mobile_navigation': True,
              'empty_filter_state': True, 'javascript_errors': errors,
              'external_request_failures': sorted(set(external_failures))}
    (output / 'browser-check.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
