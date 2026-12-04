import { apiRequest } from './client';

export const employerApi = {
  getCompany: (employerId, signal) => apiRequest(`/api/employer/company/${employerId}/`, { signal }),
  saveCompany: (employerId, body) => apiRequest(`/api/employer/company/${employerId}/`, { method: 'PUT', body }),
  listJobs: (employerId, signal) => apiRequest(`/api/employer/jobs/owner/${employerId}/`, { signal }),
  createJob: (employerId, body) => apiRequest(`/api/employer/jobs/owner/${employerId}/`, { method: 'POST', body }),
  updateJob: (id, body) => apiRequest(`/api/employer/jobs/${id}/`, { method: 'PATCH', body }),
  deleteJob: (id) => apiRequest(`/api/employer/jobs/${id}/`, { method: 'DELETE' }),
  listApplicants: (jobId, signal) => apiRequest(`/api/employer/jobs/${jobId}/applicants/`, { signal }),
  updateApplicationStatus: (applicationId, status) =>
    apiRequest(`/api/employer/applications/${applicationId}/status/`, { method: 'PATCH', body: { status } }),
};
