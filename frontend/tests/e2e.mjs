import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright';

// Run against the built production bundle (`vite preview`) built with:
// VITE_SUPABASE_URL=https://phase1-test.supabase.co,
// VITE_SUPABASE_ANON_KEY=test-only-anon-key, VITE_API_BASE_URL=http://localhost:7860.
const app = process.env.PHASE1_BROWSER_URL || 'http://127.0.0.1:4173';
const browser = await chromium.launch();
try {
  const guest = await browser.newPage();
  const guestErrors = [];
  guest.on('pageerror', err => guestErrors.push(String(err)));
  let guestHistoryRequests = 0;
  await mockApi(guest, () => { guestHistoryRequests++; });

  // Verify initial Home route renders visibly immediately even when backend /ready returns 503
  await guest.goto(app + '/', { waitUntil: 'networkidle' });
  await guest.getByRole('heading', { name: /Real-time hazard classification/i }).waitFor();
  const homeDiag = await guest.evaluate(() => {
    const root = document.getElementById('root');
    const wrapper = root?.querySelector(':scope > div');
    return {
      rootLen: root?.innerHTML?.length || 0,
      opacity: wrapper ? getComputedStyle(wrapper).opacity : null,
    };
  });
  assert.ok(homeDiag.rootLen > 1000, 'Expected mounted React root on /');
  assert.equal(homeDiag.opacity, '1', 'Expected initial / route visible at opacity 1');

  await guest.goto(app + '/dashboard');
  await guest.getByText('Sign in to view your private prediction history.').waitFor();
  await guest.getByText('7,001', { exact: true }).waitFor();
  await guest.getByText('Model Leaderboard Unavailable').waitFor();
  assert.equal(guestHistoryRequests, 0);
  await guest.goto(app + '/predict');
  await guest.waitForURL('**/login');
  await guest.getByText('Continue with Google', { exact: true }).waitFor();
  assert.deepEqual(guestErrors, [], 'Expected zero uncaught page errors in guest session');
  await guest.close();
  console.log('PASS production bundle visibility, unavailable-backend resilience, public aggregates and guest protection');

  const member = await browser.newPage();
  const memberErrors = [];
  member.on('pageerror', err => memberErrors.push(String(err)));
  await member.route('https://phase1-test.supabase.co/**', route => route.fulfill({ json: {} }));
  await member.addInitScript(() => {
    localStorage.setItem('sb-phase1-test-auth-token', JSON.stringify({
      access_token: 'test-only-token',
      refresh_token: 'test-only-refresh-token',
      expires_at: Math.floor(Date.now() / 1000) + 3600,
      user: { id: '3faf6b08-653e-4e6f-8702-c7566f573e39', email: 'member@example.test', user_metadata: {} },
    }));
  });
  const headers = [];
  await mockApi(member, request => headers.push(request.headers().authorization));
  await member.goto(app + '/dashboard');
  await member.getByRole('cell', { name: '95.0%' }).waitFor({ timeout: 8000 });
  assert.ok(headers.length > 0 && headers.every(header => header === 'Bearer test-only-token'));

  for (const [type, check] of [
    ['CSV', bytes => assert.match(bytes.toString(), /' =PRIVATE-ROW/)],
    ['XLSX', bytes => assert.equal(bytes.subarray(0, 4).toString('hex'), '504b0304')],
  ]) {
    const heading = member.getByRole('heading', { name: 'Your Private Prediction History' });
    await heading.locator('..').getByRole('button', { name: 'Export' }).click();
    const download = member.waitForEvent('download');
    await member.getByRole('button', { name: 'Download .' + type }).click();
    const file = await download;
    assert.equal(file.suggestedFilename(), 'predictions_export.' + type.toLowerCase());
    check(await readFile(await file.path()));
  }
  assert.deepEqual(memberErrors, [], 'Expected zero uncaught page errors in authenticated session');
  console.log('PASS authenticated history, CSV formula neutralization and XLSX export');
} finally {
  await browser.close();
}

async function mockApi(page, onHistory) {
  await page.route('http://localhost:7860/**', async route => {
    const url = new URL(route.request().url());
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'Authorization, Content-Type',
      'Access-Control-Allow-Methods': 'GET, OPTIONS',
    };
    if (route.request().method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers });
      return;
    }
    if (url.pathname === '/dashboard/recent') {
      onHistory(route.request());
      await route.fulfill({ headers, json: [{
        timestamp: ' =PRIVATE-ROW',
        orbiting_body: 'Earth',
        absolute_magnitude_h: 22,
        estimated_diameter_min_km: 0.11,
        estimated_diameter_max_km: 0.3,
        relative_velocity_kmph: 45000,
        miss_distance_km: 200000,
        is_hazardous: false,
        confidence: 0.95,
        is_anomaly: false,
        anomaly_score: 0.11,
        model_run_id: 'sample-run',
      }] });
    } else if (url.pathname === '/dashboard/summary') {
      await route.fulfill({ headers, json: { total_predictions: 7001, hazard_rate: 0.09, anomaly_rate: 0.02 } });
    } else if (url.pathname === '/dashboard/leaderboard') {
      await route.fulfill({ status: 200, headers, body: '<html>Proxy response</html>' });
    } else if (url.pathname === '/dashboard/champion') {
      await route.fulfill({ headers, json: { version: '18', run_id: 'sample-run' } });
    } else if (url.pathname === '/ready') {
      await route.fulfill({ status: 503, headers, body: 'Starting' });
    } else {
      await route.fulfill({ headers, json: [] });
    }
  });
}
