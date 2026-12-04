import { renderInChinese as render } from '../../test-utils';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import EmployerWorkspace, { splitSkills } from './EmployerWorkspace';
import { employerApi } from '../../api/employer';
import { ApiError } from '../../api/client';

vi.mock('../../api/employer', () => ({
  employerApi: {
    getCompany: vi.fn(), saveCompany: vi.fn(), listJobs: vi.fn(),
    createJob: vi.fn(), updateJob: vi.fn(), deleteJob: vi.fn(),
    listApplicants: vi.fn(), updateApplicationStatus: vi.fn(),
  },
}));

const user = { id: 3, username: 'employer1', display_name: 'Demo Employer', role: 'Employer' };
const job = {
  id: 7,
  title: 'Backend Engineer',
  description: 'Build services.',
  required_skills: ['Python', 'SQL'],
  created_at: '2026-10-25T00:00:00Z',
  updated_at: '2026-10-25T00:00:00Z',
};
const notFound = new ApiError('Not found', { status: 404, code: 'not_found' });

beforeEach(() => {
  vi.resetAllMocks();
  employerApi.getCompany.mockRejectedValue(notFound);
  employerApi.listJobs.mockResolvedValue([]);
});

function renderWorkspace(props = {}) {
  return render(<EmployerWorkspace user={user} onLoggedOut={vi.fn()} {...props} />);
}

it('starts with an empty company form when no profile exists yet', async () => {
  renderWorkspace();

  expect(await screen.findByRole('heading', { name: '你好，Demo Employer' })).toBeInTheDocument();
  expect(screen.getByLabelText('公司名称')).toHaveValue('');
  expect(screen.getByText(/还没有岗位/)).toBeInTheDocument();
});

it('loads an existing company profile and job list', async () => {
  employerApi.getCompany.mockResolvedValue({ company_name: 'Superball Labs', description: 'We hire.' });
  employerApi.listJobs.mockResolvedValue([job]);
  renderWorkspace();

  await waitFor(() => expect(screen.getByLabelText('公司名称')).toHaveValue('Superball Labs'));
  expect(screen.getByText('Backend Engineer')).toBeInTheDocument();
  expect(screen.getByText('技能：Python、SQL')).toBeInTheDocument();
});

it('saves the company profile through the API', async () => {
  employerApi.saveCompany.mockResolvedValue({ company_name: 'Superball Labs', description: 'We hire.' });
  renderWorkspace();

  fireEvent.change(await screen.findByLabelText('公司名称'), { target: { value: '  Superball Labs ' } });
  fireEvent.change(screen.getByLabelText('公司简介'), { target: { value: 'We hire.' } });
  fireEvent.click(screen.getByRole('button', { name: '保存公司资料' }));

  await screen.findByText('公司资料已保存。');
  expect(employerApi.saveCompany).toHaveBeenCalledWith(user.id, {
    company_name: '  Superball Labs ',
    description: 'We hire.',
  });
});

it('binds new company and job writes to the displayed employer and keeps rejected drafts', async () => {
  const changed = new ApiError('The signed-in employer changed.', { status: 403, code: 'workspace_account_changed' });
  employerApi.saveCompany.mockRejectedValue(changed);
  employerApi.createJob.mockRejectedValue(changed);
  renderWorkspace();

  const company = await screen.findByLabelText('公司名称');
  expect(employerApi.getCompany).toHaveBeenCalledWith(user.id, expect.any(AbortSignal));
  expect(employerApi.listJobs).toHaveBeenCalledWith(user.id, expect.any(AbortSignal));
  fireEvent.change(company, { target: { value: 'Original company draft' } });
  fireEvent.change(screen.getByLabelText('公司简介'), { target: { value: 'Company description' } });
  fireEvent.click(screen.getByRole('button', { name: '保存公司资料' }));

  const title = screen.getByLabelText('岗位标题');
  fireEvent.change(title, { target: { value: 'Original job draft' } });
  fireEvent.change(screen.getByLabelText('岗位描述'), { target: { value: 'Job description' } });
  fireEvent.click(screen.getByRole('button', { name: '发布岗位' }));
  await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2));
  expect(employerApi.saveCompany).toHaveBeenCalledWith(user.id, {
    company_name: 'Original company draft', description: 'Company description',
  });
  expect(employerApi.createJob).toHaveBeenCalledWith(user.id, {
    title: 'Original job draft', description: 'Job description', required_skills: [],
  });
  expect(screen.getAllByRole('alert').every((alert) => alert.textContent.includes('当前登录账号已变更'))).toBe(true);
  expect(company).toHaveValue('Original company draft');
  expect(title).toHaveValue('Original job draft');
});

it('locks the submitted company and job fields until their saves finish', async () => {
  let finishCompany;
  let finishJob;
  employerApi.saveCompany.mockImplementation(() => new Promise((resolve) => { finishCompany = resolve; }));
  employerApi.createJob.mockImplementation(() => new Promise((resolve) => { finishJob = resolve; }));
  renderWorkspace();

  const name = await screen.findByLabelText('公司名称');
  const companyDescription = screen.getByLabelText('公司简介');
  const title = screen.getByLabelText('岗位标题');
  const jobDescription = screen.getByLabelText('岗位描述');
  const skills = screen.getByLabelText('技能要求（逗号分隔，可留空）');
  fireEvent.change(name, { target: { value: 'Superball Labs' } });
  fireEvent.change(companyDescription, { target: { value: 'We hire.' } });
  fireEvent.click(screen.getByRole('button', { name: '保存公司资料' }));
  expect(name).toBeDisabled();
  expect(companyDescription).toBeDisabled();
  expect(title).toBeEnabled();

  fireEvent.change(title, { target: { value: job.title } });
  fireEvent.change(jobDescription, { target: { value: job.description } });
  fireEvent.click(screen.getByRole('button', { name: '发布岗位' }));
  for (const field of [title, jobDescription, skills]) expect(field).toBeDisabled();

  await act(async () => { finishCompany({ company_name: 'Superball Labs', description: 'We hire.' }); });
  expect(name).toBeEnabled();
  expect(title).toBeDisabled();
  await act(async () => { finishJob(job); });
  for (const field of [title, jobDescription, skills]) expect(field).toBeEnabled();
});

it('keeps the BOM in individual skills for server normalization when editing a job', async () => {
  const skills = ['\uFEFFPython'];
  const posting = { ...job, required_skills: skills };
  employerApi.listJobs.mockResolvedValue([posting]);
  employerApi.updateJob.mockResolvedValue({ ...posting, required_skills: [...skills, 'Rust'] });
  renderWorkspace();

  fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
  fireEvent.change(screen.getByLabelText('编辑技能要求'), { target: { value: '\uFEFFPython, Rust' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));
  await screen.findByText('已更新「Backend Engineer」。');
  expect(employerApi.updateJob).toHaveBeenCalledWith(7, { required_skills: ['\uFEFFPython', ' Rust'] });
});

it('publishes a job with split skills for server normalization', async () => {
  employerApi.createJob.mockResolvedValue({ ...job, id: 9, title: 'Data Engineer' });
  renderWorkspace();

  fireEvent.change(await screen.findByLabelText('岗位标题'), { target: { value: 'Data Engineer' } });
  fireEvent.change(screen.getByLabelText('岗位描述'), { target: { value: 'Pipelines.' } });
  fireEvent.change(screen.getByLabelText('技能要求（逗号分隔，可留空）'), { target: { value: 'Python， python , SQL' } });
  fireEvent.click(screen.getByRole('button', { name: '发布岗位' }));

  await screen.findByText('已发布「Data Engineer」。');
  expect(employerApi.createJob).toHaveBeenCalledWith(user.id, {
    title: 'Data Engineer',
    description: 'Pipelines.',
    required_skills: ['Python', ' python ', ' SQL'],
  });
  expect(screen.getByText(/我的岗位（1）/)).toBeInTheDocument();
});

it('edits an existing job and replaces its skills', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.updateJob.mockResolvedValue({ ...job, title: 'Senior Backend Engineer', required_skills: ['Go'] });
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '编辑' }));
  fireEvent.change(screen.getByLabelText('编辑岗位标题'), { target: { value: 'Senior Backend Engineer' } });
  fireEvent.change(screen.getByLabelText('编辑技能要求'), { target: { value: 'Go' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));

  await screen.findByText('已更新「Senior Backend Engineer」。');
  expect(employerApi.updateJob).toHaveBeenCalledWith(7, {
    title: 'Senior Backend Engineer',
    required_skills: ['Go'],
  });
});

it('leaves stored requirements out of a title-only job edit', async () => {
  const posting = { ...job, required_skills: ['Power, Query', 'SQL'] };
  employerApi.listJobs.mockResolvedValue([posting]);
  employerApi.updateJob.mockResolvedValue({ ...posting, title: 'Senior Backend Engineer' });
  renderWorkspace();

  fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
  expect(screen.getByLabelText('编辑技能要求')).toHaveValue('Power, Query, SQL');
  fireEvent.change(screen.getByLabelText('编辑岗位标题'), { target: { value: 'Senior Backend Engineer' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));

  await screen.findByText('已更新「Senior Backend Engineer」。');
  expect(employerApi.updateJob).toHaveBeenCalledWith(7, { title: 'Senior Backend Engineer' });
  expect(screen.getByText('技能：Power, Query、SQL')).toBeInTheDocument();
});

it('submits full Unicode job titles when creating or editing', async () => {
  const title = '😀'.repeat(200);
  const updatedTitle = '界' + '😀'.repeat(199);
  employerApi.createJob.mockResolvedValue({ ...job, title, required_skills: [] });
  employerApi.updateJob.mockResolvedValue({ ...job, title: updatedTitle, required_skills: [] });
  renderWorkspace();

  const createTitle = await screen.findByLabelText('岗位标题');
  expect(createTitle).not.toHaveAttribute('maxlength');
  fireEvent.change(createTitle, { target: { value: title } });
  fireEvent.change(screen.getByLabelText('岗位描述'), { target: { value: 'Build services.' } });
  fireEvent.click(screen.getByRole('button', { name: '发布岗位' }));
  expect(await screen.findByText(title, { exact: true })).toBeVisible();
  expect(employerApi.createJob).toHaveBeenCalledWith(user.id, {
    title, description: 'Build services.', required_skills: [],
  });

  fireEvent.click(screen.getByRole('button', { name: '编辑' }));
  const editTitle = screen.getByLabelText('编辑岗位标题');
  expect(editTitle).not.toHaveAttribute('maxlength');
  fireEvent.change(editTitle, { target: { value: updatedTitle } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));
  expect(await screen.findByText(updatedTitle, { exact: true })).toBeVisible();
  expect(employerApi.updateJob).toHaveBeenCalledWith(job.id, { title: updatedTitle });
});

it('keeps an over-limit title in the form and displays the server field error', async () => {
  const title = '😀'.repeat(201);
  const message = 'Ensure this field has no more than 200 characters.';
  employerApi.createJob.mockRejectedValue(new ApiError('Check the submitted fields.', {
    status: 400, fields: { title: [message] },
  }));
  renderWorkspace();

  const input = await screen.findByLabelText('岗位标题');
  fireEvent.change(input, { target: { value: title } });
  fireEvent.change(screen.getByLabelText('岗位描述'), { target: { value: 'Build services.' } });
  fireEvent.click(screen.getByRole('button', { name: '发布岗位' }));
  expect(await screen.findByRole('alert')).toHaveTextContent(message);
  expect(input).toHaveValue(title);
});

it('removes a job after the API confirms deletion', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.deleteJob.mockResolvedValue({ deleted: true, id: 7 });
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '删除' }));

  await screen.findByText('已删除「Backend Engineer」。');
  expect(employerApi.deleteJob).toHaveBeenCalledWith(7);
  expect(screen.queryByText('Backend Engineer')).toBeNull();
});

it('explains a 409 conflict instead of pretending the job was deleted', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.deleteJob.mockRejectedValue(
    new ApiError('This job still has applications or interview slots.', { status: 409, code: 'job_has_dependents' }),
  );
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '删除' }));

  expect(await screen.findByRole('alert')).toHaveTextContent('该岗位仍有申请或面试时段，无法删除。');
  expect(screen.getByText('Backend Engineer')).toBeInTheDocument();
});

it('sends the visitor back to login when the session expired', async () => {
  const onLoggedOut = vi.fn();
  employerApi.listJobs.mockRejectedValue(new ApiError('Not authenticated', { status: 401 }));
  renderWorkspace({ onLoggedOut });

  await waitFor(() => expect(onLoggedOut).toHaveBeenCalled());
});

it('escapes user-controlled job text instead of injecting markup', async () => {
  const hostile = '<script>alert(1)</script>';
  employerApi.listJobs.mockResolvedValue([{ ...job, title: hostile, description: 'Safe description.' }]);
  renderWorkspace();

  expect(await screen.findByText(hostile)).toBeInTheDocument();
  expect(document.querySelector('script')).toBeNull();
});

it('splitSkills keeps entered characters and supported separators', () => {
  expect(splitSkills(' Python , python ,, SQL\nGo；Rust ')).toEqual([' Python ', ' python ', ' SQL', 'Go', 'Rust ']);
  expect(splitSkills('')).toEqual([]);
});

const applicant = {
  id: 11,
  candidate_id: 5,
  display_name: 'Demo Candidate 1',
  skills: ['python', 'sql'],
  match_score: 100,
  status: 'Pending',
  booking: null,
  created_at: '2026-11-03T00:00:00Z',
  updated_at: '2026-11-03T00:00:00Z',
};

it('reloads the open applicants panel when a dependent blocks job deletion', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValueOnce([]).mockResolvedValue([applicant]);
  employerApi.deleteJob.mockRejectedValue(new ApiError('Job has dependents.', { status: 409, code: 'job_has_dependents' }));
  renderWorkspace();

  fireEvent.click(await screen.findByRole('button', { name: '申请人', exact: true }));
  await screen.findByText('还没有人投递这个岗位。');
  fireEvent.click(screen.getByRole('button', { name: '删除', exact: true }));

  expect(await screen.findByRole('alert')).toHaveTextContent('该岗位仍有申请或面试时段，无法删除。');
  expect(await screen.findByText(applicant.display_name)).toBeVisible();
  expect(screen.queryByText('还没有人投递这个岗位。')).not.toBeInTheDocument();
  expect(employerApi.listApplicants.mock.calls).toEqual([[job.id], [job.id]]);
});

it('lists applicants with score, skills and status for an owned posting', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValue([applicant]);
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));

  expect(await screen.findByText('Demo Candidate 1')).toBeInTheDocument();
  expect(screen.getByText('匹配分 100')).toBeInTheDocument();
  expect(screen.getByText('技能：python、sql')).toBeInTheDocument();
  expect(screen.getByText('申请人（1）')).toBeInTheDocument();
  expect(screen.getByLabelText('Demo Candidate 1 的申请状态（求职者 #5）')).toHaveValue('Pending');
  expect(employerApi.listApplicants).toHaveBeenCalledWith(7);
});

it('distinguishes equally ranked same-name applicants before changing their status', async () => {
  const first = { ...applicant, display_name: 'Alex Lee' };
  const second = { ...first, id: 12, candidate_id: 6 };
  const updated = { ...second, status: 'Accepted' };
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValueOnce([first, second]).mockResolvedValue([first, updated]);
  employerApi.updateApplicationStatus.mockResolvedValue(updated);
  renderWorkspace();

  fireEvent.click(await screen.findByRole('button', { name: '申请人', exact: true }));
  const panel = await screen.findByRole('list', { name: `${job.title} 的申请人` });
  expect(within(panel).getByText('求职者 #5')).toBeVisible();
  expect(within(panel).getByText('求职者 #6')).toBeVisible();
  const firstStatus = within(panel).getByRole('combobox', { name: 'Alex Lee 的申请状态（求职者 #5）' });
  const secondStatus = within(panel).getByRole('combobox', { name: 'Alex Lee 的申请状态（求职者 #6）' });
  expect(firstStatus).toHaveValue('Pending');
  expect(secondStatus).toHaveValue('Pending');

  fireEvent.change(secondStatus, { target: { value: 'Accepted' } });
  await waitFor(() => expect(employerApi.updateApplicationStatus).toHaveBeenCalledWith(second.id, 'Accepted'));
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Alex Lee 的申请状态（求职者 #6）' })).toHaveValue('Accepted'));
  expect(screen.getByRole('combobox', { name: 'Alex Lee 的申请状态（求职者 #5）' })).toHaveValue('Pending');
});

it('refreshes the open applicant panel and reorders scores after job skills change', async () => {
  const rustApplicant = {
    ...applicant, id: 12, candidate_id: 6, display_name: 'Demo Candidate 3', skills: ['rust'], match_score: 0,
  };
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants
    .mockResolvedValueOnce([applicant, rustApplicant])
    .mockResolvedValueOnce([{ ...rustApplicant, match_score: 100 }, { ...applicant, match_score: 0 }]);
  employerApi.updateJob.mockResolvedValue({ ...job, required_skills: ['Rust'] });
  renderWorkspace();

  await screen.findByText(job.title);
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));
  const before = await screen.findByRole('list', { name: `${job.title} 的申请人` });
  const [firstBefore] = within(before).getAllByRole('listitem');
  expect(firstBefore).toHaveTextContent('Demo Candidate 1');
  expect(firstBefore).toHaveTextContent('匹配分 100');

  fireEvent.click(screen.getByRole('button', { name: '编辑' }));
  fireEvent.change(screen.getByLabelText('编辑技能要求'), { target: { value: 'Rust' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));

  await screen.findByText('技能：Rust');
  await waitFor(() => {
    const panel = screen.getByRole('list', { name: `${job.title} 的申请人` });
    const [first, second] = within(panel).getAllByRole('listitem');
    expect(first).toHaveTextContent('Demo Candidate 3');
    expect(first).toHaveTextContent('匹配分 100');
    expect(second).toHaveTextContent('Demo Candidate 1');
    expect(second).toHaveTextContent('匹配分 0');
  });
  expect(employerApi.listApplicants.mock.calls).toEqual([[job.id], [job.id]]);
});

it('ignores a pre-save applicant response that arrives after the refreshed ranking', async () => {
  let finishPreviousLoad;
  const updatedApplicant = { ...applicant, match_score: 0 };
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants
    .mockImplementationOnce(() => new Promise((resolve) => { finishPreviousLoad = resolve; }))
    .mockResolvedValueOnce([updatedApplicant]);
  employerApi.updateJob.mockResolvedValue({ ...job, required_skills: ['Rust'] });
  renderWorkspace();

  await screen.findByText(job.title);
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));
  fireEvent.click(screen.getByRole('button', { name: '编辑' }));
  fireEvent.change(screen.getByLabelText('编辑技能要求'), { target: { value: 'Rust' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));

  await screen.findByText('匹配分 0');
  await act(async () => finishPreviousLoad([applicant]));
  expect(screen.getByText('匹配分 0')).toBeInTheDocument();
  expect(screen.queryByText('匹配分 100')).not.toBeInTheDocument();
});

it('shows an empty state when nobody applied', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValue([]);
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));

  expect(await screen.findByText('还没有人投递这个岗位。')).toBeInTheDocument();
});

it('changes an applicant status through the API and reflects the new value', async () => {
  const updated = { ...applicant, status: 'Interviewing' };
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValueOnce([applicant]).mockResolvedValueOnce([updated]);
  employerApi.updateApplicationStatus.mockResolvedValue(updated);
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));
  fireEvent.change(await screen.findByLabelText('Demo Candidate 1 的申请状态（求职者 #5）'), {
    target: { value: 'Interviewing' },
  });

  await waitFor(() => expect(employerApi.updateApplicationStatus).toHaveBeenCalledWith(11, 'Interviewing'));
  await waitFor(() =>
    expect(screen.getByLabelText('Demo Candidate 1 的申请状态（求职者 #5）')).toHaveValue('Interviewing'),
  );
  expect(screen.getByText('已将「Demo Candidate 1」设为面试中。')).toBeInTheDocument();
});

it('refreshes the applicant ranking when a status update returns a changed match score', async () => {
  const second = {
    ...applicant, id: 12, candidate_id: 6, display_name: 'Demo Candidate 2', skills: ['python'], match_score: 50,
  };
  const third = {
    ...applicant, id: 13, candidate_id: 7, display_name: 'Demo Candidate 3', skills: ['rust'], match_score: 0,
  };
  const updated = { ...applicant, skills: ['rust'], match_score: 0, status: 'Rejected' };
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants
    .mockResolvedValueOnce([applicant, second, third])
    .mockResolvedValueOnce([second, updated, third]);
  employerApi.updateApplicationStatus.mockResolvedValue(updated);
  renderWorkspace();

  await screen.findByText(job.title);
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));
  const name = `${job.title} 的申请人`;
  const before = await screen.findByRole('list', { name });
  expect(within(before).getAllByText(/^匹配分 /).map((score) => score.textContent)).toEqual([
    '匹配分 100', '匹配分 50', '匹配分 0',
  ]);

  fireEvent.change(screen.getByLabelText('Demo Candidate 1 的申请状态（求职者 #5）'), {
    target: { value: 'Rejected' },
  });

  await waitFor(() => {
    const panel = screen.getByRole('list', { name });
    expect(within(panel).getAllByText(/^匹配分 /).map((score) => score.textContent)).toEqual([
      '匹配分 50', '匹配分 0', '匹配分 0',
    ]);
    const [first] = within(panel).getAllByRole('listitem');
    expect(first).toHaveTextContent('Demo Candidate 2');
    expect(within(panel).getByLabelText('Demo Candidate 1 的申请状态（求职者 #5）')).toHaveValue('Rejected');
  });
  expect(employerApi.listApplicants.mock.calls).toEqual([[job.id], [job.id]]);
});

it('surfaces a failed applicant load without claiming that there are no applicants', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockRejectedValue(new ApiError('面试时段服务不可用', { status: 500 }));
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));

  expect(await screen.findByRole('alert')).toHaveTextContent('面试时段服务不可用');
  expect(screen.getByText('Backend Engineer')).toBeInTheDocument();
  expect(screen.queryByText('还没有人投递这个岗位。')).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: /申请人.*0/ })).not.toBeInTheDocument();
});

it('collapses the applicant panel when the toggle is pressed again', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValue([applicant]);
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));
  await screen.findByText('Demo Candidate 1');
  fireEvent.click(screen.getByRole('button', { name: '收起申请人' }));

  await waitFor(() => expect(screen.queryByText('Demo Candidate 1')).toBeNull());
});

it('shows a booking time in Beijing time when an interview is arranged', async () => {
  employerApi.listJobs.mockResolvedValue([job]);
  employerApi.listApplicants.mockResolvedValue([
    { ...applicant, status: 'Interviewing', booking: { id: 3, slot_id: 9, start_at: '2026-11-08T01:00:00Z', end_at: '2026-11-08T01:30:00Z' } },
  ]);
  renderWorkspace();

  await screen.findByText('Backend Engineer');
  fireEvent.click(screen.getByRole('button', { name: '申请人' }));

  expect(await screen.findByText(/09:00（北京时间）/)).toBeInTheDocument();
});
