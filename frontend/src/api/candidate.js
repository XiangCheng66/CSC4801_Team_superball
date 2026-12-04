import { apiRequest } from './client';

export const candidateApi = {
  profile: (userId, signal) => apiRequest(`/api/candidate/profiles/${userId}/`, { signal }),
  saveProfile: (userId, body) => apiRequest(`/api/candidate/profiles/${userId}/`, { method: 'PUT', body }),
  resume: (userId, signal) => apiRequest(`/api/candidate/resumes/${userId}/`, { signal }),
  saveResume: (userId, resume_text) => apiRequest(`/api/candidate/resumes/${userId}/`, { method: 'PUT', body: { resume_text } }),
  recommendations: (signal) => apiRequest('/api/candidate/recommendations/', { signal }),
};
