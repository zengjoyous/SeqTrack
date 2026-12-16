from flask import current_app, make_response
from flask_restful import Api

from .analysis import (
    AnalysisRunCompletion,
    AnalysisRunDetail,
    AnalysisRunEvents,
    AnalysisRunExecute,
    AnalysisRunQC,
    AnalysisRunFail,
    AnalysisRunList,
    AnalysisRunProvenance,
    AnalysisRunRetry,
    AnalysisRunReview,
    AnalysisRunStart,
)
from .admin import (
    AdminProjects,
    AdminUserDetail,
    AdminUserPassword,
    AdminUsers,
    ProjectMemberDetail,
    ProjectMembers,
    UserDirectory,
)
from .auth import Login, Me
from .files import FileDownload, FilePreview, ProjectStagingFiles
from .uploads import LabMembers, ProjectUploads
from .imports import ImportBatchList
from .projects import (
    ProjectDetail,
    ProjectLibraries,
    ProjectList,
    ProjectSamples,
    ShareableSamples,
    ProjectSequencingRuns,
    ProjectStats,
)
from .samples import ProjectFiles, SampleDetail, SampleFiles, SampleQC
from .workflows import WorkflowList


class FlaskErrorApi(Api):
    def error_router(self, original_handler, error):
        return original_handler(error)


def register_api(app):
    api = FlaskErrorApi(app, prefix="/api/v1")

    def output_json(data, code, headers=None):
        response = make_response(current_app.json.dumps(data) + "\n", code)
        response.headers["Content-Type"] = "application/json; charset=utf-8"
        response.headers.extend(headers or {})
        return response

    api.representations["application/json"] = output_json
    api.add_resource(Login, "/auth/login")
    api.add_resource(Me, "/auth/me")
    api.add_resource(ProjectList, "/projects")
    api.add_resource(ProjectDetail, "/projects/<int:project_id>")
    api.add_resource(ProjectSamples, "/projects/<int:project_id>/samples")
    api.add_resource(ProjectLibraries, "/projects/<int:project_id>/libraries")
    api.add_resource(ProjectSequencingRuns, "/projects/<int:project_id>/sequencing-runs")
    api.add_resource(ProjectFiles, "/projects/<int:project_id>/files")
    api.add_resource(ProjectStagingFiles, "/projects/<int:project_id>/staging-files")
    api.add_resource(ProjectStats, "/projects/<int:project_id>/stats")
    api.add_resource(ShareableSamples, "/samples")
    api.add_resource(SampleDetail, "/samples/<int:sample_id>")
    api.add_resource(SampleFiles, "/samples/<int:sample_id>/files")
    api.add_resource(SampleQC, "/samples/<int:sample_id>/qc")
    api.add_resource(WorkflowList, "/workflows")
    api.add_resource(AnalysisRunList, "/analysis-runs")
    api.add_resource(AnalysisRunDetail, "/analysis-runs/<int:run_id>")
    api.add_resource(AnalysisRunStart, "/analysis-runs/<int:run_id>/start")
    api.add_resource(AnalysisRunFail, "/analysis-runs/<int:run_id>/fail")
    api.add_resource(AnalysisRunCompletion, "/analysis-runs/<int:run_id>/completion")
    api.add_resource(AnalysisRunRetry, "/analysis-runs/<int:run_id>/retry")
    api.add_resource(AnalysisRunReview, "/analysis-runs/<int:run_id>/review")
    api.add_resource(AnalysisRunProvenance, "/analysis-runs/<int:run_id>/provenance")
    api.add_resource(AnalysisRunEvents, "/analysis-runs/<int:run_id>/events")
    api.add_resource(ImportBatchList, "/import-batches")
    api.add_resource(FileDownload, "/files/<int:file_id>/download")
    api.add_resource(FilePreview, "/files/<int:file_id>/preview")
    api.add_resource(ProjectUploads, "/projects/<int:project_id>/uploads")
    api.add_resource(AnalysisRunExecute, "/analysis-runs/<int:run_id>/execute")
    api.add_resource(AnalysisRunQC, "/analysis-runs/<int:run_id>/qc")
    api.add_resource(LabMembers, "/members")
    api.add_resource(ProjectMembers, "/projects/<int:project_id>/members")
    api.add_resource(ProjectMemberDetail, "/projects/<int:project_id>/members/<int:user_id>")
    api.add_resource(UserDirectory, "/users")
    api.add_resource(AdminUsers, "/admin/users")
    api.add_resource(AdminUserDetail, "/admin/users/<int:user_id>")
    api.add_resource(AdminUserPassword, "/admin/users/<int:user_id>/password")
    api.add_resource(AdminProjects, "/admin/projects")
