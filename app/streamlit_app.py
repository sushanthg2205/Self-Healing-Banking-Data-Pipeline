"""Read-only Streamlit dashboard for the Self-Healing Banking Data Pipeline."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.dashboard.dashboard_service import DashboardService  # noqa: E402

st.set_page_config(
    page_title="Banking Operations Control Tower",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded",
)


def display_value(value: Any, default: str = "Not available") -> str:
    """Format optional values for display."""
    if value is None or value == "":
        return default
    return str(value)


def display_timestamp(value: Any) -> str:
    """Format ISO timestamps for the dashboard."""
    if not value:
        return "Not available"

    try:
        return pd.to_datetime(value, utc=True).strftime("%d %b %Y, %H:%M UTC")
    except (ValueError, TypeError):
        return str(value)


def make_dataframe(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Build a display dataframe from record dictionaries."""
    if not records:
        return pd.DataFrame()

    return pd.DataFrame(records)


@st.cache_data(ttl=30, show_spinner=False)
def load_dashboard_snapshot() -> dict[str, Any]:
    """Load a dashboard snapshot with a short cache lifetime."""
    return DashboardService().load_dashboard_data()


def show_empty_state(message: str) -> None:
    """Display a consistent empty-state message."""
    st.info(message)


def show_overview(data: dict[str, Any]) -> None:
    """Render the operations overview."""
    summary = data["summary"]
    breakdowns = data["breakdowns"]

    st.subheader("Banking operations overview")
    st.caption("Live local repository snapshot. Data refreshes when you select Refresh dashboard.")

    metrics = [
        ("Total incidents", summary["total_incidents"]),
        ("Open incidents", summary["open_incidents"]),
        ("Investigating", summary["investigating_incidents"]),
        ("Critical incidents", summary["critical_incidents"]),
        ("Repair proposals", summary["total_repairs"]),
        ("Awaiting approval", summary["approval_required"]),
        ("Completed workflows", summary["completed_workflows"]),
        ("Failed workflows", summary["failed_workflows"]),
    ]

    for start in range(0, len(metrics), 4):
        columns = st.columns(4)
        for column, (label, value) in zip(columns, metrics[start : start + 4], strict=False):
            column.metric(label, value)

    st.divider()

    left, right = st.columns(2)

    with left:
        st.markdown("#### Incidents by severity")
        severity = breakdowns["incidents_by_severity"]
        if severity:
            st.bar_chart(pd.Series(severity, name="Incidents"))
        else:
            show_empty_state("No incident severity records are available.")

    with right:
        st.markdown("#### Incidents by dataset")
        datasets = breakdowns["incidents_by_dataset"]
        if datasets:
            st.bar_chart(pd.Series(datasets, name="Incidents"))
        else:
            show_empty_state("No dataset breakdown is available.")

    left, right = st.columns(2)

    with left:
        st.markdown("#### Repair proposal status")
        repairs = breakdowns["repairs_by_status"]
        if repairs:
            st.bar_chart(pd.Series(repairs, name="Repairs"))
        else:
            show_empty_state("No repair proposals are recorded.")

    with right:
        st.markdown("#### Workflow status")
        workflows = breakdowns["workflows_by_status"]
        if workflows:
            st.bar_chart(pd.Series(workflows, name="Workflows"))
        else:
            show_empty_state("No workflow records are available.")

    st.divider()

    st.markdown("#### Operational observations")

    observations = [
        f"{summary['unresolved_incidents']} unresolved incidents across "
        f"{summary['total_affected_rows']} affected rows.",
        f"{summary['approval_required']} repair proposals require approval.",
        f"{summary['waiting_workflows']} workflows are waiting for approval.",
        f"{summary['total_notifications']} notifications are recorded.",
        f"{summary['total_operational_events']} operational events are recorded.",
    ]

    for observation in observations:
        st.write(f"• {observation}")


def show_incidents(data: dict[str, Any]) -> None:
    """Render incident investigation records."""
    incidents = data["incidents"]

    st.subheader("Incident intelligence")
    st.caption("Filter and inspect detected banking data quality incidents.")

    if not incidents:
        show_empty_state("No incidents have been recorded.")
        return

    severity_values = sorted({str(item.get("severity", "UNKNOWN")) for item in incidents})
    status_values = sorted({str(item.get("status", "UNKNOWN")) for item in incidents})
    dataset_values = sorted({str(item.get("dataset_name", "UNKNOWN")) for item in incidents})

    col1, col2, col3 = st.columns(3)

    with col1:
        selected_severity = st.multiselect(
            "Severity",
            severity_values,
            default=severity_values,
        )

    with col2:
        selected_status = st.multiselect(
            "Incident status",
            status_values,
            default=status_values,
        )

    with col3:
        selected_dataset = st.multiselect(
            "Dataset",
            dataset_values,
            default=dataset_values,
        )

    filtered = [
        incident
        for incident in incidents
        if str(incident.get("severity", "UNKNOWN")) in selected_severity
        and str(incident.get("status", "UNKNOWN")) in selected_status
        and str(incident.get("dataset_name", "UNKNOWN")) in selected_dataset
    ]

    st.metric("Matching incidents", len(filtered))

    table_records = [
        {
            "Incident ID": item.get("incident_id"),
            "Dataset": item.get("dataset_name"),
            "Rule": item.get("rule_id"),
            "Severity": item.get("severity"),
            "Status": item.get("status"),
            "Affected rows": item.get("affected_rows", 0),
            "Detected at": display_timestamp(item.get("detected_at")),
            "Message": item.get("message"),
        }
        for item in filtered
    ]

    if table_records:
        st.dataframe(
            pd.DataFrame(table_records),
            use_container_width=True,
            hide_index=True,
        )
    else:
        show_empty_state("No incidents match the selected filters.")

    st.markdown("#### Incident evidence")

    for incident in filtered:
        title = (
            f"{incident.get('incident_id', 'Unknown')} · "
            f"{incident.get('severity', 'UNKNOWN')} · "
            f"{incident.get('dataset_name', 'Unknown dataset')}"
        )

        with st.expander(title):
            st.write("**Rule:**", display_value(incident.get("rule_id")))
            st.write("**Message:**", display_value(incident.get("message")))
            st.write(
                "**Affected rows:**",
                incident.get("affected_rows", 0),
                "/",
                incident.get("total_rows", 0),
            )
            st.write(
                "**Detected:**",
                display_timestamp(incident.get("detected_at")),
            )
            st.write("**Observed values:**")
            st.json(incident.get("observed_values") or [])
            st.write("**Evidence:**")
            st.json(incident.get("evidence") or {})


def show_repairs(data: dict[str, Any]) -> None:
    """Render repair proposals and their approval lifecycle."""
    repairs = data["repairs"]

    st.subheader("Repair management")
    st.caption(
        "Review proposed corrections, risk levels and approval metadata. "
        "This dashboard cannot approve or execute repairs."
    )

    if not repairs:
        show_empty_state("No repair proposals are available.")
        return

    table_records = [
        {
            "Repair ID": item.get("repair_id"),
            "Incident ID": item.get("incident_id"),
            "Dataset": item.get("dataset_name"),
            "Repair type": item.get("repair_type"),
            "Risk": item.get("risk_level"),
            "Status": item.get("status"),
            "Approval required": item.get("requires_approval"),
            "Approved by": item.get("approved_by"),
            "Applied by": item.get("applied_by"),
            "Created": display_timestamp(item.get("created_at")),
        }
        for item in repairs
    ]

    st.dataframe(
        pd.DataFrame(table_records),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("#### Proposal details")

    for repair in repairs:
        title = (
            f"{repair.get('repair_id', 'Unknown')} · "
            f"{repair.get('status', 'UNKNOWN')} · "
            f"{repair.get('risk_level', 'UNKNOWN')} risk"
        )

        with st.expander(title):
            st.write("**Title:**", display_value(repair.get("title")))
            st.write("**Root cause:**", display_value(repair.get("root_cause")))
            st.write(
                "**Proposed change:**",
                display_value(repair.get("proposed_change")),
            )
            st.write("**Rationale:**", display_value(repair.get("rationale")))

            st.write("**Target files:**")
            st.write(repair.get("target_files") or [])

            st.write("**Manual review steps:**")
            st.write(repair.get("manual_review_steps") or [])

            st.write("**Prohibited actions:**")
            st.write(repair.get("prohibited_actions") or [])

            st.write("**Approval metadata**")
            st.json(
                {
                    "requires_approval": repair.get("requires_approval"),
                    "approved_by": repair.get("approved_by"),
                    "approval_reason": repair.get("approval_reason"),
                    "approved_at": repair.get("approved_at"),
                    "applied_by": repair.get("applied_by"),
                    "applied_at": repair.get("applied_at"),
                }
            )

            if repair.get("validation"):
                st.write("**Validation result:**")
                st.json(repair["validation"])

            if repair.get("verification"):
                st.write("**Verification result:**")
                st.json(repair["verification"])

            if repair.get("code_patch"):
                st.warning(
                    "A code patch is present in this proposal. "
                    "It is not displayed or executed by this dashboard."
                )


def show_workflows(data: dict[str, Any]) -> None:
    """Render workflow execution history."""
    workflows = data["workflows"]

    st.subheader("Workflow orchestration history")
    st.caption("Historical pipeline execution and approval-waiting states.")

    if not workflows:
        show_empty_state("No workflow executions have been recorded.")
        return

    table_records = [
        {
            "Workflow ID": item.get("workflow_id"),
            "Batch ID": item.get("batch_id"),
            "Status": item.get("status"),
            "Current stage": item.get("current_stage"),
            "Incidents": len(item.get("incident_ids") or []),
            "Repairs": len(item.get("repair_ids") or []),
            "Created": display_timestamp(item.get("created_at")),
            "Updated": display_timestamp(item.get("updated_at")),
            "Completed": display_timestamp(item.get("completed_at")),
            "Error": item.get("error"),
        }
        for item in workflows
    ]

    st.dataframe(
        pd.DataFrame(table_records),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("#### Workflow execution details")

    for workflow in workflows:
        title = f"{workflow.get('workflow_id', 'Unknown')} · {workflow.get('status', 'UNKNOWN')}"

        with st.expander(title):
            st.write("**Current stage:**", workflow.get("current_stage"))
            st.write("**Batch ID:**", workflow.get("batch_id"))
            st.write("**Incident IDs:**", workflow.get("incident_ids") or [])
            st.write("**Repair IDs:**", workflow.get("repair_ids") or [])
            st.write("**Error:**", workflow.get("error") or "None")
            st.write("**Stage results:**")
            st.json(workflow.get("stage_results") or {})


def show_system_health(data: dict[str, Any]) -> None:
    """Render available persistence and monitoring health information."""
    st.subheader("System health and persistence")
    st.caption(
        "This page reports recorded health information. "
        "Missing monitoring records are not treated as healthy results."
    )

    summary = data["summary"]
    source_counts = data["source_counts"]

    st.markdown("#### Operational data availability")

    source_rows = [
        {"Source": name.title(), "Records": count} for name, count in source_counts.items()
    ]

    if source_rows:
        st.dataframe(
            pd.DataFrame(source_rows),
            use_container_width=True,
            hide_index=True,
        )
    else:
        show_empty_state("No source-count metadata is available.")

    st.markdown("#### Monitoring coverage")

    coverage = [
        ("Notifications", summary["total_notifications"]),
        ("Operational events", summary["total_operational_events"]),
        ("Metric points", summary["total_metric_points"]),
    ]

    columns = st.columns(3)
    for column, (label, count) in zip(columns, coverage, strict=True):
        column.metric(label, count)

    if not any(count for _, count in coverage):
        st.warning(
            "No notification, event or metric records were found. "
            "Monitoring coverage cannot be assessed from these empty datasets."
        )

    st.divider()
    st.markdown("#### Persistence reconciliation")

    reconciliation = data.get("persistence_reconciliation")

    if reconciliation is None:
        show_empty_state(
            "No persistence reconciliation is included in this operational "
            "report. The local JSON health-check report is a separate read-only "
            "report and is not automatically merged into this dashboard."
        )
    else:
        st.json(reconciliation)

    st.divider()
    st.markdown("#### Operational report metadata")

    st.write("**Report ID:**", display_value(data.get("report_id")))
    st.write("**Generated at:**", display_timestamp(data.get("generated_at")))


def main() -> None:
    """Run the Streamlit application."""
    st.title("🏦 Banking Operations Control Tower")
    st.caption("Self-Healing Banking Data Pipeline | Local operations and recovery visibility")

    with st.sidebar:
        st.title("Operations")
        st.caption("Control Tower Navigation")

        page = st.radio(
            "Dashboard section",
            [
                "Overview",
                "Incidents",
                "Repair Management",
                "Workflow History",
                "System Health",
            ],
        )

        st.divider()

        if st.button("Refresh dashboard", use_container_width=True):
            load_dashboard_snapshot.clear()
            st.rerun()

        st.caption("Read-only monitoring interface")
        st.caption("No repair approval or execution actions are available.")

    try:
        with st.spinner("Loading banking operations data..."):
            data = load_dashboard_snapshot()
    except Exception as exc:
        st.error("Unable to load the operational dashboard data.")
        st.exception(exc)
        st.stop()

    if page == "Overview":
        show_overview(data)
    elif page == "Incidents":
        show_incidents(data)
    elif page == "Repair Management":
        show_repairs(data)
    elif page == "Workflow History":
        show_workflows(data)
    elif page == "System Health":
        show_system_health(data)

    st.divider()
    st.caption(
        f"Report: {display_value(data.get('report_id'))} · "
        f"Snapshot: {display_timestamp(data.get('generated_at'))} · "
        "Local prototype — not a production banking control system."
    )


if __name__ == "__main__":
    main()
