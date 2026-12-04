import { expect, test } from '@playwright/test';

const stamp = Date.now().toString().slice(-6);
const title = `E2E Engineer ${stamp}`;
const renamed = `E2E Senior Engineer ${stamp}`;

async function signInEmployer(page, username, displayName) {
  await page.goto('/');
  await page.getByLabel('用户名', { exact: true }).fill(username);
  await page.getByLabel('密码', { exact: true }).fill('LocalDemo!2026');
  await page.getByRole('button', { name: '登录账号', exact: true }).click();
  await expect(page.getByRole('heading', { name: `你好，${displayName}` })).toBeVisible();
}

test('employer maintains the company profile and job postings', async ({ page }) => {
  await signInEmployer(page, 'employer1', 'Demo Employer 1');

  await page.getByLabel('公司名称').fill('Superball Labs');
  await page.getByLabel('公司简介').fill('We build matching tools.');
  await page.getByRole('button', { name: '保存公司资料' }).click();
  await expect(page.getByText('公司资料已保存。')).toBeVisible();

  await page.getByLabel('岗位标题').fill(title);
  await page.getByLabel('岗位描述').fill('Own the matching pipeline end to end.');
  await page.getByLabel('技能要求（逗号分隔，可留空）').fill('Python, SQL, python');
  await page.getByRole('button', { name: '发布岗位' }).click();
  await expect(page.getByText(`已发布「${title}」。`)).toBeVisible();
  const row = page.locator('li', { hasText: title });
  await expect(row.getByText('技能：Python、SQL')).toBeVisible();
  await row.getByRole('button', { name: '编辑' }).click();
  await page.getByLabel('编辑岗位标题').fill(renamed);
  await page.getByLabel('编辑技能要求').fill('Go');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(`已更新「${renamed}」。`)).toBeVisible();

  await page.screenshot({ path: 'test-results/employer-workspace.png', fullPage: true });

  const updated = page.locator('li', { hasText: renamed });
  await updated.getByRole('button', { name: '删除' }).click();
  await expect(page.getByText(`已删除「${renamed}」。`)).toBeVisible();
  await expect(page.locator('li', { hasText: renamed })).toHaveCount(0);
});

test('employer workspace stays usable on a phone viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInEmployer(page, 'employer1', 'Demo Employer 1');

  const longTitle = 'W'.repeat(200 - stamp.length) + stamp;
  const row = page.locator('.employer-workspace .job-list > li').filter({
    has: page.getByText(longTitle, { exact: true }),
  });
  const fitsViewport = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

  await page.getByLabel('岗位标题', { exact: true }).fill(longTitle);
  await page.getByLabel('岗位描述', { exact: true }).fill('Mobile layout regression.');
  await page.getByRole('button', { name: '发布岗位', exact: true }).click();
  await expect(row).toBeVisible();
  await expect.poll(fitsViewport).toBe(true);

  await page.reload();
  await expect(row).toBeVisible();
  await expect.poll(fitsViewport).toBe(true);
  for (const name of ['申请人', '编辑', '删除']) {
    const button = row.getByRole('button', { name, exact: true });
    await expect(button).toBeVisible();
    const bounds = await button.boundingBox();
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  }
  await page.screenshot({ path: 'test-results/employer-mobile.png', fullPage: true });
  await row.getByRole('button', { name: '删除', exact: true }).click();
  await expect(row).toHaveCount(0);
});

test('switching employer accounts in another tab leaves both stale writes rejected', async ({ page, context }) => {
  await signInEmployer(page, 'employer1', 'Demo Employer 1');
  const name = page.getByLabel('公司名称');
  await expect(name).toHaveValue('Superball Labs');
  await name.fill('Unsaved first employer company');
  await page.getByLabel('岗位标题', { exact: true }).fill('Unsaved first employer job');
  await page.getByLabel('岗位描述', { exact: true }).fill('Draft description');

  const otherTab = await context.newPage();
  try {
    await otherTab.goto('/');
    await otherTab.getByRole('button', { name: '退出登录' }).click();
    await signInEmployer(otherTab, 'employer2', 'Demo Employer 2');
    const read = async (path) => (await (await otherTab.request.get(path)).json()).data;
    const companyBefore = await read('/api/employer/company/');
    const jobsBefore = await read('/api/employer/jobs/');

    await page.getByRole('button', { name: '保存公司资料' }).click();
    await page.getByRole('button', { name: '发布岗位', exact: true }).click();
    await expect(page.getByText('当前登录账号已变更。请先刷新账号信息，再继续编辑。', { exact: true })).toHaveCount(2);
    await expect(name).toHaveValue('Unsaved first employer company');
    expect(await read('/api/employer/company/')).toEqual(companyBefore);
    expect(await read('/api/employer/jobs/')).toEqual(jobsBefore);

    await page.getByRole('button', { name: '刷新账号信息' }).click();
    await expect(page.getByRole('heading', { name: '你好，Demo Employer 2' })).toBeVisible();
    await expect(name).toHaveValue(companyBefore.company_name);
  } finally {
    await otherTab.close();
  }
});
