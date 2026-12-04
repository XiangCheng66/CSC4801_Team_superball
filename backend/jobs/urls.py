from django.urls import path

from applications.employer_views import JobApplicantsView
from jobs.views import JobDetailView, JobListCreateView

urlpatterns = [
    path("", JobListCreateView.as_view(), name="employer-job-list"),
    path("owner/<int:employer_id>/", JobListCreateView.as_view(), name="employer-job-list-owner"),
    path("<int:job_id>/applicants/", JobApplicantsView.as_view(), name="employer-job-applicants"),
    path("<int:job_id>/", JobDetailView.as_view(), name="employer-job-detail"),
]
