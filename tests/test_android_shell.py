"""Android shell App (docs/73): the APK download page on the preview server, the
preview launcher wiring, and static guarantees of apps/android (back handling, native
settings, no signing secrets in the repository). The real-device run is
tools/android/shell_e2e.py; its evidence is under reports/evidence/."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_play_mobile import Server  # noqa: E402  (real acceptance server in a subprocess)

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'apps/android'
MAIN = APP / 'app/src/main'
KOTLIN = MAIN / 'java/com/poketactics/shell'


class ApkDownload(unittest.TestCase):
    def test_download_page_and_apk_come_from_the_app_dir(self):
        with tempfile.TemporaryDirectory() as app_dir:
            apk = b'PK\x03\x04' + os.urandom(2048)
            Path(app_dir, 'PokeTactics.apk').write_bytes(apk)
            Path(app_dir, 'PokeTactics.json').write_text(json.dumps({
                'versionName': '1.0.7', 'versionCode': 7, 'commit': 'abc1234', 'defaultUrl': 'https://10.0.0.5:8821/play',
                'builtAt': '2026-11-27 10:00 CST', 'sha256': 'f' * 64, 'certSha256': 'e' * 64}))
            server = Server('--app-dir', app_dir)
            try:
                status, headers, body = server.get('/app')
                page = body.decode()
                self.assertEqual(status, 200)
                self.assertIn('href="/app/PokeTactics.apk"', page)
                self.assertIn('name="viewport" content="width=device-width', page, 'phone-width page')
                self.assertIn('/hub/assets/portal.css', page, 'site navigation styles')
                for needle in ('1.0.7', 'abc1234', 'https://10.0.0.5:8821/play', '允许来自此来源的应用', '仍然安装'):
                    self.assertIn(needle, page)
                # The shell App's 「检查更新」 reads the version record (docs/73 §10).
                status, headers, body = server.get('/app/PokeTactics.json')
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)['versionCode'], 7)
                self.assertIn('application/json', headers['Content-Type'])
                self.assertEqual(headers['Cache-Control'], 'no-store')
                status, headers, body = server.get('/app/PokeTactics.apk')
                self.assertEqual(body, apk)
                self.assertEqual(headers['Content-Type'], 'application/vnd.android.package-archive')
                self.assertIn('attachment; filename="PokeTactics.apk"', headers['Content-Disposition'])
            finally:
                server.close()

    def test_without_an_apk_the_page_says_how_to_build_one(self):
        server = Server()
        try:
            status, _, body = server.get('/app/')
            self.assertEqual(status, 200)
            self.assertIn('tools/android/build.sh', body.decode())
            for path in ('/app/PokeTactics.apk', '/app/PokeTactics.json'):
                with self.assertRaises(urllib.error.HTTPError) as missing:
                    server.get(path)
                self.assertEqual(missing.exception.code, 404)
                missing.exception.close()
        finally:
            server.close()


class PreviewWiring(unittest.TestCase):
    def test_launcher_serves_the_app_dir_only_on_servers_that_know_it(self):
        run = (ROOT / 'tools/preview/run.sh').read_text()
        self.assertIn("grep -q -- '--app-dir' tools/acceptance/server.py", run)
        self.assertIn('--app-dir "$PREVIEW_APP_DIR"', run)
        install = (ROOT / 'tools/preview/install.sh').read_text()
        self.assertIn('PREVIEW_APP_DIR=$PREVIEW_APP_DIR', install, 'written to the env file run.sh reads')

    def test_android_scripts_parse_and_are_executable(self):
        for name in ('build.sh', 'setup_sdk.sh'):
            path = ROOT / 'tools/android' / name
            result = subprocess.run(['bash', '-n', str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, name + result.stderr)
            self.assertTrue(os.access(path, os.X_OK), f'{name} is executable')
        for script in ('shell_e2e.py', 'design_shell_e2e.py', 'update_e2e.py'):
            result = subprocess.run([sys.executable, '-m', 'py_compile', str(ROOT / 'tools/android' / script)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, script + result.stderr)

    def test_build_script_keeps_trust_narrow_and_keys_outside_the_repo(self):
        build = (ROOT / 'tools/android/build.sh').read_text()
        self.assertIn('<base-config cleartextTrafficPermitted="false">', build, 'no cleartext to the internet')
        self.assertIn('includeSubdomains=\\"false\\"', build, 'only the preview machine addresses')
        self.assertIn('openssl x509 -in "$ca" -outform PEM', build, 'only the public CA certificate is bundled')
        self.assertIn('$HOME/.config/poketactics-android', build)
        self.assertNotIn('ca.key', build)


class AndroidProject(unittest.TestCase):
    def test_manifest_back_orientation_and_permissions(self):
        manifest = (MAIN / 'AndroidManifest.xml').read_text()
        self.assertIn('android:enableOnBackInvokedCallback="true"', manifest, 'predictive back goes to the callback')
        self.assertIn('android:screenOrientation="portrait"', manifest)
        self.assertIn('android.permission.VIBRATE', manifest)
        self.assertIn('@xml/network_security_config', manifest)
        self.assertRegex(manifest, r'SettingsActivity"\s+android:exported="false"', 'settings not reachable from other apps')

    def test_back_never_walks_the_webview_history(self):
        main = (KOTLIN / 'MainActivity.kt').read_text()
        self.assertIn('OnBackPressedCallback(true)', main)
        self.assertIn('window.PokeTacticsShell', main)
        self.assertFalse(re.search(r'\.goBack\(|canGoBack', main), 'no history.back in the WebView')
        self.assertFalse('override fun onBackPressed' in main, 'back goes through the dispatcher only')
        self.assertIn('R.string.exit_title', main)

    def test_native_experience_settings(self):
        main = (KOTLIN / 'MainActivity.kt').read_text()
        for needle in ('FLAG_KEEP_SCREEN_ON', 'mediaPlaybackRequiresUserGesture = false', 'domStorageEnabled = true',
                       'WindowInsetsCompat.Type.systemBars()', 'BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE',
                       'setSystemGestureExclusionRects', 'R.string.error_retry', 'addWebMessageListener'):
            self.assertIn(needle, main)
        # The bridge is origin-scoped; addJavascriptInterface would expose it to every frame.
        self.assertFalse(re.search(r'\.addJavascriptInterface\(', main), 'no addJavascriptInterface bridge')
        vibes = (KOTLIN / 'Vibes.kt').read_text()
        self.assertIn('VibrationEffect.createWaveform', vibes)

    def test_no_signing_secrets_or_private_keys_in_the_project(self):
        ignore = (APP / '.gitignore').read_text()
        for pattern in ('*.jks', '*.keystore', 'keystore.properties', 'app/src/generated/'):
            self.assertIn(pattern, ignore)
        tracked = subprocess.run(['git', 'ls-files', 'apps/android', 'tools/android'], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.split()
        for name in tracked:
            self.assertFalse(re.search(r'\.(jks|keystore|p12|pem|key)$|keystore\.properties$', name), name)
            path = ROOT / name
            if path.suffix in ('.jar', '.png'):
                continue
            self.assertNotIn('PRIVATE KEY', path.read_text(errors='replace'), name)


class AppUpdate(unittest.TestCase):
    """docs/73 §10: 检查更新 / 下载安装 / 刷新游戏内容."""

    def test_installer_hand_off_is_narrow(self):
        manifest = (MAIN / 'AndroidManifest.xml').read_text()
        self.assertIn('android.permission.REQUEST_INSTALL_PACKAGES', manifest)
        self.assertRegex(manifest, r'androidx\.core\.content\.FileProvider"\s+android:authorities="\$\{applicationId\}\.updates"'
                                   r'\s+android:exported="false"\s+android:grantUriPermissions="true"')
        paths = (MAIN / 'res/xml/update_paths.xml').read_text()
        self.assertIn('<cache-path name="updates" path="updates/" />', paths)
        self.assertNotRegex(paths, r'<(files|external|root)-path', 'only the downloaded updates are shared')

    def test_updater_verifies_before_installing(self):
        updater = (KOTLIN / 'Updater.kt').read_text()
        for needle in ('/app/PokeTactics.json', '/app/PokeTactics.apk', '"${activity.packageName}.updates"',
                       'MessageDigest.getInstance("SHA-256")', 'info.sha256', 'archive.packageName != activity.packageName',
                       'code <= BuildConfig.VERSION_CODE', 'incoming != installed', 'canRequestPackageInstalls()',
                       'ACTION_MANAGE_UNKNOWN_APP_SOURCES', 'FLAG_GRANT_READ_URI_PERMISSION'):
            self.assertIn(needle, updater)
        panel = (KOTLIN / 'UpdatePanel.kt').read_text()
        for needle in ('R.string.update_retry', 'bar.progress', 'updater.install(', 'onRefresh()',
                       '"download_failed" -> check(thenDownload = true)'):
            self.assertIn(needle, panel)

    def test_menu_bridge_and_refresh(self):
        main = (KOTLIN / 'MainActivity.kt').read_text()
        for needle in ('"app" -> when', '"update" ->', '"refresh" ->', '"hello" -> notifyPage()', 'quietUpdateCheck()',
                       'webView.clearCache(true)', 'serviceWorker.getRegistrations', 'PokeTacticsShell.onNative',
                       'updater.resumePendingInstall()'):
            self.assertIn(needle, main)
        self.assertNotIn('localStorage.clear', main, 'refreshing keeps the save slot')
        settings = (KOTLIN / 'SettingsActivity.kt').read_text()
        self.assertIn('MainActivity.ACTION_UPDATE', settings)
        self.assertIn('MainActivity.ACTION_REFRESH', settings)
        page = (ROOT / 'tools/acceptance/play.html').read_text()
        self.assertRegex(page, r'id="phone-menu-app" aria-label="App" hidden', 'hidden until the App answers')
        self.assertIn('data-app-action="update"', page)
        self.assertIn('data-app-action="refresh"', page)


if __name__ == '__main__':
    unittest.main()
