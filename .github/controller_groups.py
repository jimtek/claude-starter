"""Run one measured partition of the starter controller suite in CI."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_anchor_local


# Assign the longest tests first to the lightest group. Rebalance after timing
# the complete suite. New tests must be assigned before any group can pass.
GROUPS = [
    [
        "test_decision_fields_stop_publication",
        "test_recovery_handles_incomplete_markers",
        "test_local_pr_retry_reuses_matching_request",
        "test_changed_review_inputs_block_save",
        "test_review_recovers_without_original",
        "test_followup_rechecks_intervening_changes",
        "test_formatted_paths_and_pending_records_before_approval",
        "test_prepare_merge_before_live_write",
        "test_local_worker_refuses_stale_results",
        "test_captured_delta_target",
        "test_install_uses_independent_pin",
        "test_host_https_transport",
        "test_github_cli_state_stays_outside_checkout",
        "test_publication_continues_after_github_cli_writes_state",
        "test_companion_hook_selection",
        "test_recovery_preserves_extra_bytes",
        "test_required_authentication_survives_candidate_edits",
        "test_runtime_cpu_budget",
        "test_save_names_an_evidence_line_added_after_the_review",
        "test_evidence_line_before_the_review_passes_local_verification",
        "test_runtime_lifecycle",
        "test_trusted_git_protects_the_default_branch_in_every_letter_case",
    ],
    [
        "test_companion_handoff_references_stop_before_pr_lookup",
        "test_private_records_without_feature_numbers_and_shared_paths",
        "test_followup_requires_portable_validation_first",
        "test_followup_falls_back_on_uncertain_coverage",
        "test_copied_task_titles_and_public_issue_text",
        "test_draft_and_private_records_normalize_filenames_together",
        "test_publication_stops_on_changed_proof",
        "test_followup_rechecks_the_private_map_before_dispatch",
        "test_local_history_checks_each_parent",
        "test_worker_refreshes_only_candidate_revisions",
        "test_protected_read_output_options",
        "test_protected_fetch_binds_the_configured_branch",
        "test_upgrade_coverage_matches_the_approved_tree",
        "test_stub_approval_cannot_move_between_tasks",
        "test_changed_cutoff_prevents_reuse",
        "test_late_approval_blocks_delivery",
        "test_primary_proof_controls_reuse",
        "test_unproved_setup_blocks_delivery",
        "test_declined_recovery_cannot_authorize_publication",
        "test_changed_setup_approval_invalidates_reuse",
        "test_stale_verification_cannot_be_reused",
        "test_path_changes_invalidate_reuse",
        "test_incompatible_controls_preserve_activation",
        "test_old_receipts_require_fresh_checks",
        "test_upgrade_replaces_only_the_approved_worker_image",
        "test_upgrade_replaces_no_image_in_authenticated_mode",
        "test_changed_requirements_prevent_reuse",
        "test_incomplete_batch_cannot_reach_review",
        "test_path_approval_survives_relocation_and_reuse",
        "test_relocated_companion_preserves_test_paths",
        "test_linked_scope_cannot_cover_another_feature",
        "test_large_isolated_checker",
        "test_installed_evidence_check_precedes_project_commands",
        "test_protected_checks_receive_the_merge_check_base",
        "test_push_requires_approved_remote_head",
        "test_protected_branch_identity",
        "test_adoption_metadata",
        "test_upgrade_keeps_authenticated_mode",
        "test_publication_refuses_the_default_branch_in_every_letter_case",
        "test_commit_hook_blocks_main_when_a_tag_has_the_same_name",
    ],
    [
        "test_copied_marked_finding_stops_publication",
        "test_followup_detects_ignored_gitlinks",
        "test_focused_capture_restart_preserves_consent",
        "test_publication_rechecks_changed_coverage_inputs",
        "test_publication_reuses_verified_groups",
        "test_push_preserves_fast_forward_only",
        "test_followup_selection_and_recovery",
        "test_local_review_requires_fresh_reviewer",
        "test_private_publication_fields",
        "test_installed_merge_refusals",
        "test_backing_directory_identity",
        "test_commit_parent_stays_bound",
        "test_interrupted_upgrade_preserves_restrictions",
        "test_local_policy_precedes_discovery",
        "test_copied_decision_cannot_authorize_another_report",
        "test_local_save_recovery",
        "test_registration_refuses_redirected_parents",
        "test_recovered_task_stays_unpublished_until_review_succeeds",
    ],
    [
        "test_review_fields_stop_publication",
        "test_publication_replays_ignored_gitlinks",
        "test_companion_drafts_check_committed_headings_and_subjects",
        "test_quoted_review_statements_stop_publication",
        "test_local_push_rechecks_pr_after_hook",
        "test_history_backup_does_not_authorize_private_recovery",
        "test_private_sentences_and_public_issue_priorities",
        "test_changed_optional_line_fails_local_verification",
        "test_save_with_optional_lines_reports_failures_and_retries_once",
        "test_installed_current_work_merge",
        "test_session_commit_identity",
        "test_local_hook_refusal_blocks_write",
        "test_incompatible_upgrade_keeps_the_previous_installation",
        "test_unlaunchable_controls_keep_pin",
        "test_setup_registers_local_final_review",
        "test_review_content_survives_presentation_changes",
        "test_merge_grant_refuses_the_default_branch_in_another_letter_case",
    ],
    [
        "test_public_review_instructions_in_companion_drafts",
        "test_followup_requires_complete_check_proof",
        "test_companion_numbered_headings_stop_before_pr_lookup",
        "test_formatted_references_and_older_companion_revisions",
        "test_damaged_focused_capture_requires_full_review",
        "test_local_pr_update_preserves_concurrent_edits",
        "test_private_review_records_are_identified_by_section",
        "test_spaced_criterion_ids_stop_before_pr_lookup",
        "test_review_recovery_preserves_conflicts",
        "test_owned_merge_rollback",
        "test_planning_routes_final_decisions",
        "test_session_directory_identity",
        "test_session_refuses_identity_drift",
        "test_worker_before_activation",
        "test_decision_label_format_does_not_change_private_fields",
        "test_new_registration_defaults_to_local",
    ],
    [
        "test_companion_drafts_protect_other_features_and_allow_public_numbers",
        "test_local_pr_approves_existing_text_update",
        "test_private_statements_and_reasons_stop_publication",
        "test_recovery_handles_damaged_capture_before_save",
        "test_publication_falls_back_without_complete_check_proof",
        "test_publication_pending_entry",
        "test_private_ids_stop_local_publication",
        "test_local_publication_requires_exact_approval",
        "test_private_main_bookkeeping",
        "test_owner_decision_on_a_blocker_reaches_the_pull_request",
        "test_refused_push_names_the_kept_review_record",
        "test_failed_check_stops_a_pull_request_with_all_findings_decided",
        "test_local_pr_requires_matching_original",
        "test_required_hook_matches_copy",
        "test_exact_local_entry",
        "test_registration_creates_private_parents",
        "test_discovery_before_probe",
        "test_registration_refuses_substituted_home",
        "test_registration_rejects_directory_aliases",
        "test_commit_hook_blocks_main_in_every_letter_case",
    ],
]


def select(index, groups):
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_anchor_local)
    tests = [test for case in suite for test in case]
    by_id = {test.id(): test for test in tests}
    prefix = "test_anchor_local.LocalTests."
    assigned = [prefix + name for group in groups for name in group]
    if not 1 <= index <= len(groups) or not all(groups):
        raise ValueError("missing or empty controller group")
    if len(set(assigned)) != len(assigned) or len(by_id) != len(tests):
        raise ValueError("duplicate controller test")
    if set(assigned) != by_id.keys():
        raise ValueError(f"update controller groups for {sorted(set(assigned) ^ by_id.keys())}")
    return unittest.TestSuite(by_id[prefix + name] for name in groups[index - 1])


if __name__ == "__main__":
    selected = select(int(sys.argv[1]), GROUPS)
    result = unittest.TextTestRunner(verbosity=2).run(selected)
    sys.exit(not result.wasSuccessful())
