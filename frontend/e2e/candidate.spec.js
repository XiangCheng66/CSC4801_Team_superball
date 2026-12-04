import { expect, test } from '@playwright/test';

async function register(page, displayName = 'Browser Candidate') {
  const username = `e2e_candidate_${Date.now()}`;
  await page.goto('/');
  await page.getByRole('button', { name: '创建账号', exact: true }).click();
  await page.getByLabel('用户名', { exact: true }).fill(username);
  await page.getByLabel('显示名称', { exact: true }).fill(displayName);
  await page.getByLabel('邮箱', { exact: true }).fill(`${username}@example.test`);
  await page.getByLabel('密码', { exact: true }).fill('BrowserDemo!2026');
  await page.getByRole('button', { name: '创建账号并登录' }).click();
  await expect(page.getByRole('heading', { name: `你好，${displayName}` })).toBeVisible();
  await expect(page.getByLabel('技术技能')).toBeVisible();
  return (await (await page.request.get('/api/auth/me/')).json()).data;
}

async function put(context, path, data) {
  const csrf = await (await context.get('/api/auth/csrf/')).json();
  return context.put(path, { data, headers: { 'X-CSRFToken': csrf.data.csrfToken } });
}

test('switching accounts in another tab blocks stale profile and resume saves', async ({ page, context }) => {
  const first = await register(page, 'First Private Candidate');
  const resume = page.getByLabel('文字简历');
  await resume.fill('First candidate private resume');
  await page.getByRole('button', { name: '保存简历' }).click();
  await expect(page.getByText('简历已保存，仅你本人可以访问。')).toBeVisible();

  const otherTab = await context.newPage();
  try {
    await otherTab.goto('/');
    await otherTab.getByRole('button', { name: '退出登录' }).click();
    await expect(otherTab.getByRole('heading', { name: '欢迎回来' })).toBeVisible();
    await register(otherTab, 'Second Private Candidate');
    await otherTab.getByLabel('文字简历').fill('Second candidate private resume');
    await otherTab.getByRole('button', { name: '保存简历' }).click();
    await expect(otherTab.getByText('简历已保存，仅你本人可以访问。')).toBeVisible();

    await page.getByLabel('显示名称', { exact: true }).fill('Unsaved first account name');
    await resume.fill('Unsaved first account resume');
    await page.getByRole('button', { name: '保存资料', exact: true }).click();
    await page.getByRole('button', { name: '保存简历', exact: true }).click();
    await expect(page.getByText('当前登录账号已变更。请先刷新账号信息，再继续编辑。', { exact: true })).toHaveCount(2);
    await expect(page.getByText('简历已保存，仅你本人可以访问。')).toHaveCount(0);
    const otherProfile = (await (await otherTab.request.get('/api/candidate/profile/')).json()).data;
    const otherResume = (await (await otherTab.request.get('/api/candidate/resume/')).json()).data;
    expect(otherProfile.display_name).toBe('Second Private Candidate');
    expect(otherResume.resume_text).toBe('Second candidate private resume');

    await page.getByRole('button', { name: '刷新账号信息' }).click();
    await expect(page.getByRole('heading', { name: '你好，Second Private Candidate' })).toBeVisible();
    await expect(resume).toHaveValue('Second candidate private resume');
    const forbidden = await page.request.get(`/api/candidate/resumes/${first.id}/`);
    expect(forbidden.status()).toBe(403);
    expect(await forbidden.text()).not.toContain('First candidate private resume');
  } finally {
    await otherTab.close();
  }
});

test('candidate saves and reloads private raw text; direct cross-user access is forbidden', async ({ page, request }) => {
  const owner = await register(page);
  const raw = '  <script>alert(1)</script>\n中文经历与项目  ';
  await page.getByLabel('显示名称', { exact: true }).fill('Updated Browser Candidate');
  await page.getByLabel('技术技能').fill(' Python，SQL\npython');
  await page.getByRole('button', { name: '保存资料', exact: true }).click();
  await expect(page.getByRole('heading', { name: '你好，Updated Browser Candidate' })).toBeVisible();
  await page.getByLabel('文字简历').fill(raw);
  await page.getByRole('button', { name: '保存简历', exact: true }).click();
  await expect(page.getByText('简历已保存，仅你本人可以访问。')).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('技术技能')).toHaveValue('python, sql');
  await expect(page.getByLabel('文字简历')).toHaveValue(raw);
  await page.getByText('纯文本预览').click();
  expect(await page.locator('.resume-preview pre').textContent()).toBe(raw);
  expect(await page.locator('.resume-preview script').count()).toBe(0);
  const profile = await (await page.request.get('/api/candidate/profile/')).json();
  expect(profile.data.resume_text).toBeUndefined();

  const username = `e2e_other_${Date.now()}`;
  const csrf = await (await request.get('/api/auth/csrf/')).json();
  const created = await request.post('/api/auth/register/', { headers: { 'X-CSRFToken': csrf.data.csrfToken }, data: { username, email: `${username}@example.test`, password: 'BrowserDemo!2026', role: 'Candidate' } });
  expect(created.status()).toBe(201);
  const other = (await created.json()).data;
  expect((await request.get(`/api/candidate/resumes/${owner.id}/`)).status()).toBe(403);
  expect((await put(request, `/api/candidate/resumes/${owner.id}/`, { resume_text: 'intrusion' })).status()).toBe(403);
  expect((await page.request.get(`/api/candidate/resumes/${other.id}/`)).status()).toBe(403);
  expect((await (await page.request.get('/api/candidate/resume/')).json()).data.resume_text).toBe(raw);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: 'test-results/candidate-profile-desktop.png', fullPage: true });
});

test('recommendations use newly saved skills, retain zero-score jobs and fit a mobile screen', async ({ page }) => {
  await register(page);
  await page.getByLabel('技术技能').fill('Python');
  await page.getByRole('button', { name: '保存资料', exact: true }).click();
  await expect(page.getByText('资料已保存。')).toBeVisible();
  await page.getByRole('button', { name: '岗位推荐', exact: true }).click();
  const backend = page.getByRole('article').filter({ has: page.getByRole('heading', { name: '[DEMO-A2] Backend Developer', exact: true }) });
  const open = page.getByRole('article').filter({ has: page.getByRole('heading', { name: '[DEMO-A2] Generalist', exact: true }) });
  await expect(backend.getByLabel('匹配分 50 分')).toBeVisible();
  await expect(open.getByLabel('匹配分 100 分')).toBeVisible();
  await backend.getByText('查看岗位描述').click();
  await expect(backend.getByText('Build reliable services with Python and SQL.')).toBeVisible();
  await page.getByRole('button', { name: '个人资料', exact: true }).click();
  await page.getByLabel('技术技能').fill('Rust');
  await page.getByRole('button', { name: '保存资料', exact: true }).click();
  await expect(page.getByText('资料已保存。')).toBeVisible();
  await page.getByRole('button', { name: '岗位推荐', exact: true }).click();
  await expect(backend.getByLabel('匹配分 0 分')).toBeVisible();
  await page.getByRole('button', { name: '个人资料', exact: true }).click();
  await page.getByLabel('技术技能').fill('Python, SQL');
  await page.getByRole('button', { name: '保存资料', exact: true }).click();
  await expect(page.getByText('资料已保存。')).toBeVisible();
  await page.getByRole('button', { name: '岗位推荐', exact: true }).click();
  await expect(backend.getByLabel('匹配分 100 分')).toBeVisible();
  const ranked = (await (await page.request.get('/api/candidate/recommendations/')).json()).data;
  expect(await page.getByRole('article').getByRole('heading').allTextContents()).toEqual(ranked.map((job) => job.title));
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: 'test-results/candidate-jobs-mobile.png', fullPage: true });
});
