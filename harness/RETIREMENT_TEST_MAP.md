# Batch 2b-3 / 2c 测试迁移审计

来源：修改前 HEAD 91b8832 的测试函数与修改后的对应测试。表格按函数计数，pytest 统计按参数展开后的实例计数；两者不能直接相减。仅已删除格式/API 的专属断言列 OLD_ONLY；仍适用的行为列 ported 并给出检查位置。旧 schema 的表示规则不强加给 V2。缺失或模糊证据不能列“已覆盖”，须补测。以下均为离线 Mock 行为验证，不是模型测量。

完整套件分母只含 harness/tests 与 visualization/tests；数据集自带业务单测不在该分母，另表列出。

# Harness test migration audit

Scope: old test function names from modified harness modules; parameterized functions count once here, pytest counts instances. OLD_ONLY denotes removed-format/API behavior; ported rows identify V2 or retained generic invariant coverage. No skip/xfail used.

| Original test | Classification / replacement |
|---|---|
| `test_stage1.py::test_prompt_whitelist` | ported → `test_v2_qa.py::test_validation_uses_all_contexts_and_role_facts` |
| `test_stage1.py::test_parse_errors_keep_denominator_and_raw` | ported → `test_v2_ported_qa.py::test_parse_errors_keep_denominator_and_raw` |
| `test_stage1.py::test_budget_blocks_before_network_and_never_truncates` | ported → `test_v2_ported_qa.py::test_budget_blocks_before_network_and_never_truncates` |
| `test_stage1.py::test_cases_do_not_share_failure_counts` | ported → `test_v2_ported_qa.py::test_cases_do_not_share_failure_counts` |
| `test_stage1.py::test_stage1_recipe_validation` | OLD_ONLY — handwritten seed dialogues/anchor/watch schema |
| `test_stage1.py::test_watched_hashes_distinguish_missing_from_real` | OLD_ONLY — legacy optional watched_files hashes; V2 compiled input binding rejects missing evidence |
| `test_stage1.py::test_env_initial_plus_two_retries_no_business_failures` | ported → `test_stage2.py::test_stage2_infrastructure_two_retries_without_business_failures + test_v2_ported_qa.py::test_environment_abort_preserves_raw_partial_evidence` |
| `test_stage1.py::test_project_future_protocol_absent_from_unchanged_prompts` | OLD_ONLY — legacy external_profiles QA prompt format |
| `test_stage1_closure.py::test_old_report_identity_or_fingerprint_mismatch` | ported → `test_v2_ported_qa.py::test_raw_replay_rejects_inconsistent_evidence` |
| `test_stage1_closure.py::test_current_inputs_invalidate_prior_report` | ported → `test_v2_ported_qa.py::test_current_inputs_invalidate_prior_report` |
| `test_stage1_closure.py::test_old_report_rejects_missing_or_inconsistent_raw_evidence` | ported → `test_v2_ported_qa.py::test_raw_replay_rejects_inconsistent_evidence` |
| `test_stage1_closure.py::test_raw_replay_ignores_summary_scores_and_saved_parsed` | ported → `test_v2_ported_qa.py::test_raw_replay_rejects_inconsistent_evidence (V2 rejects forged summaries instead of ignoring them)` |
| `test_stage1_closure.py::test_new_types_work_through_calibration_and_replay` | OLD_ONLY — legacy arbitrary schema calibration; strict parsers retained, V2 compiled task uses string_int_map |
| `test_stage1_closure.py::test_provider_overrun_is_budget_stop_and_keeps_measured_usage` | ported → `test_v2_ported_qa.py::test_provider_overrun_preserves_accounting` |
| `test_stage1_closure.py::test_meta_words_case_insensitive` | OLD_ONLY — legacy seed-dialogue validation (renderer banned-word tests retained) |
| `test_stage1_closure.py::test_invalid_expected_preserves_prior_and_later_errors` | OLD_ONLY — legacy validator error accumulation |
| `test_stage1_closure.py::test_structural_exception_preserves_prior_errors` | OLD_ONLY — legacy validator error accumulation |
| `test_stage1_closure.py::test_negative_control_worst_case` | ported → `test_v2_ported_qa.py::test_parse_errors_keep_denominator_and_raw` |
| `test_stage1_closure.py::test_b1_c_worst_case_uses_actual_b2_c` | ported → `test_v2_ported_qa.py::test_parse_errors_keep_denominator_and_raw (V2 negative-control upper bound)` |
| `test_stage1_closure.py::test_raw_replay_cannot_bypass_evidence_pause` | ported → `test_v2_ported_qa.py::test_project_negative_control_pause_keeps_raw_and_never_retries` |
| `test_stage1_closure.py::test_new_qa_entity_partition_is_mandatory` | ported → `test_compiler.py::test_overlap_fails` |
| `test_stage1_closure.py::test_entity_partition_defaults_to_true` | OLD_ONLY — legacy entity_partition default |
| `test_stage1_closure.py::test_no_change_is_rejected_after_canonical_scoring` | ported → `test_compiler.py::test_C_equal_previous_version_rejected` |
| `test_stage1_closure.py::test_evidence_pause_does_not_charge_failure_or_auto_retry` | ported → `test_v2_ported_qa.py::test_project_negative_control_pause_keeps_raw_and_never_retries` |
| `test_stage1_closure.py::test_budget_stop_is_not_env_error_or_business_failure` | ported → `test_v2_ported_qa.py::test_stage2_interruptions_do_not_charge_business_failure` |
| `test_stage1_closure.py::test_project_target_slots_unique` | OLD_ONLY — legacy validate_dataset target_slot schema |
| `test_stage1_closure.py::test_project_locked_facts_not_valid_exit` | OLD_ONLY — legacy seed validator locked_facts exit schema |
| `test_stage1_closure.py::test_kept_validator_legal` | OLD_ONLY — legacy seed schema |
| `test_stage1_closure.py::test_kept_validator_invalid` | OLD_ONLY — legacy seed schema |
| `test_stage1_closure.py::test_kept_validator_hard_and_dimension` | OLD_ONLY — legacy seed difficulty metadata |
| `test_project.py::test_removing_other_case_keeps_executable_judge` | ported → `test_v2_coding.py::test_reference_wrong_paths_and_transformations (standalone compiled case)` |
| `test_project.py::test_parallel_matches_serial_and_binds_lock` | ported → `test_v2_end_to_end.py::test_project_stage_one_to_five_offline + test_project.py::test_parallel_failure_is_local_and_budget_is_reserved` |
| `test_project.py::test_resume_act_and_reject_modified_checkpoint` | OLD_ONLY — old acts checkpoint resume executor; V2 renderer does not use act checkpoints |
| `test_project.py::test_project_rejects_disordered_or_overlapping_cases` | OLD_ONLY — old manually authored schedule/material writable overlays |
| `test_project.py::test_pair_mismatch_and_source_unknown` | ported → `test_project_scoring.py::test_missing_classification_is_unknown + test_v2_project.py::test_loader_compiles_and_binds_inputs` |
| `test_project.py::test_one_case_failure_keeps_other_exam_records` | ported → `test_candidate_errors.py::test_one_case_environment_failure_keeps_peer_evidence` |
| `test_project.py::test_static_case_failure_does_not_cancel_peer_calibration` | OLD_ONLY — old case_errors permitting partially invalid project; V2 compiler rejects invalid project before runs |
| `test_project.py::test_unreleased_symbols_and_cross_case_entities` | ported → `test_stage3.py::test_future_only_denied_even_if_accidentally_added_to_union + test_compiler.py::test_overlap_fails` |
| `test_project.py::test_partial_fragment_does_not_credit_whole_fact` | ported → `test_project_scoring.py::test_gaps_forged_offsets_duplicates_and_ambiguous_text_get_no_credit` |
| `test_project.py::test_changed_coding_examples_and_common_snapshot_fail_closed` | ported → `test_v2_project.py::test_loader_compiles_and_binds_inputs + test_v2_end_to_end.py::test_project_stage_one_to_five_offline` |
| `test_project.py::test_budget_stop_preserves_coding_cell` | ported → `test_v2_coding.py::test_budget_stop_archives_incomplete_report` |
| `test_project.py::test_dual_gate_requires_evidence_on_each_axis` | ported → `test_v2_e2e.py::test_compiled_project_stages_one_to_three + test_v2_ported_qa.py::test_review_requires_each_axis_and_real_citation` |
| `test_project.py::test_resume_interrupted_cli_without_retesting_and_reuse_fingerprint` | ported → `test_v2_e2e.py::test_compiled_project_stages_one_to_three (digest-bound cached review; old qa_from import removed)` |
| `test_project.py::test_observation_table_shows_only_public_rows_and_keeps_entity_order` | OLD_ONLY — legacy observation_columns TSV rendering |
| `test_project.py::test_review_rejects_missing_citation_and_tampered_summaries` | ported → `test_v2_e2e.py::test_compiled_project_stages_one_to_three + test_v2_ported_qa.py::test_review_requires_each_axis_and_real_citation` |
| `test_memory_stage4.py::test_paired_gap_exports_and_negative_transfer_denominators` | ported → `test_project_scoring.py::test_complete_macro_counts_business_errors + test_v2_exam.py::test_complete_gating_and_rank` |
| `test_memory_stage4.py::test_environment_errors_not_failed_business_or_gap` | ported → `test_project_scoring.py::test_incomplete_cannot_publish_macro` |
| `test_memory_stage4.py::test_project_pairing_uses_one_frozen_retrieval_for_both_tracks` | ported → `test_v2_end_to_end.py::test_project_stage_one_to_five_offline` |
| `test_memory_stage4.py::test_project_env_abort_saves_partial_report` | ported → `test_candidate_errors.py::test_one_case_environment_failure_keeps_peer_evidence` |
| `test_memory_stage4.py::test_project_coding_memory_bridge_closes_workspace` | ported → `test_v2_coding.py::test_measurement_memory_bridge_closes_workspace` |
| `test_memory_stage4.py::test_whitebox_support_missing_and_dead_end_polarity` | OLD_ONLY — removed regex gold/rubric whitebox scoring |
| `test_stage3.py::test_project_event_integrity_hash_rejects` | OLD_ONLY — old acts checkpoint hash; V2 final evidence lock tamper covered by V2 end-to-end |
| `test_stage3.py::test_project_qa_chain_thresholds_and_no_spoiler` | ported → `test_v2_history.py::test_fixed_validation_ablation_replay` |
| `test_stage3.py::test_project_threshold_violation_fails` | ported → `test_v2_history.py::test_fixed_validation_ablation_replay` |
| `test_stage3.py::test_project_full_requires_every_context_correct` | ported → `test_v2_history.py::test_fixed_validation_ablation_replay` |
| `test_stage3.py::test_project_rejected_option_requires_explicit_denial` | ported → `test_v2_history.py::test_render_rejects_null_same_model_and_exhaustion` |
| `test_stage3.py::test_project_parse_error_denominator_and_env_abort` | ported → `test_v2_ported_qa.py::test_parse_errors_keep_denominator_and_raw + test_v2_ported_qa.py::test_environment_abort_preserves_raw_partial_evidence` |
| `test_stage3.py::test_project_generation_rejects_unexpressed_denial` | ported → `test_v2_history.py::test_render_rejects_null_same_model_and_exhaustion` |
| `test_execution.py::test_calibration` | ported → `test_v2_ported_qa.py::test_parse_errors_keep_denominator_and_raw` |
| `test_project_scoring.py::test_incomplete_nine_to_one_is_provisional_macro` | ported → `test_project_scoring.py::test_incomplete_cannot_publish_macro (V2 incomplete runs publish no rates)` |
| `test_project_scoring.py::test_missing_case_and_duplicate_cells_cannot_be_complete` | ported → `test_project_scoring.py::test_incomplete_cannot_publish_macro` |
| `test_project_scoring.py::test_complete_macro_counts_business_errors` | ported → `test_project_scoring.py::test_complete_macro_counts_business_errors` |
| `test_project_scoring.py::test_split_complete_event_covers_same_facts_as_whole` | ported → `test_project_scoring.py::test_split_complete_event_covers_same_facts_as_whole` |
| `test_project_scoring.py::test_rendered_chunk_spans_and_fact_specific_spans` | ported → `test_project_scoring.py::test_split_complete_event_covers_same_facts_as_whole (V2 whole-event evidence; legacy fact spans removed)` |
| `test_project_scoring.py::test_gaps_forged_offsets_duplicates_and_ambiguous_text_get_no_credit` | ported → `test_project_scoring.py::test_gaps_forged_offsets_duplicates_and_ambiguous_text_get_no_credit` |
| `test_project_scoring.py::test_missing_classification_is_unknown_and_invalid_annotations_fail_closed` | ported → `test_project_scoring.py::test_missing_classification_is_unknown + test_v2_exam.py::test_attribution` |
| `test_stage2.py::test_runner_disabled_cannot_open_transport` | OLD_ONLY — removed CodingRunner API; coding_session disabled guard test retained |
| `test_stage2.py::test_env_error_not_imputed_as_zero` | ported → `test_candidate_errors.py::test_one_case_environment_failure_keeps_peer_evidence` |

## visualization 测试迁移映射

判断标准：测试名为旧 HEAD 中的测试函数；仍适用于 V2 的只读、证据、恢复、Gate 与熔断不变量保留并移植。旧格式路径、幕状态机、固定锚点的表示约束属于 OLD_ONLY；不将其原样带入 V2。无整测试函数删除、无 skip/xfail，原 42 个参数展开用例迁移并扩充为 46 个。

| 原测试/覆盖 | 处理与 V2 对应 |
|---|---|
| test_service:test_two_failures_cannot_be_reset | 原 4 阶段参数移植并扩至 5 阶段；每阶段两次失败及三种控制均不能绕过 |
| test_round_recovery_without_regeneration / test_interrupt_requires_retry_and_restarts_stage | Stage 3 幕夹具 → Stage 4 V2 skeleton 事件夹具；恢复、显式重试、无失败计数均保留 |
| test_harness_hooks_and_session | Factory 事件断言保留；OLD_ONLY ActStreamSession 的旧 facts/acts 游标断言 → V2 skeleton 格式和顺序；实际恢复由上两项及 gates 测试覆盖 |
| test_gates_single_round_and_completion / test_demo_inflight_stage_is_queryable | 五阶段；Stage 4 单事件、未来文本隔离、锁与 Gate；新增 Stage 5 完成后 Gate 必须确认 |
| test_demo_missing_verification_fails_without_zero_result | V2 Stage 4 缺验真失败，无补零或发布结果 |
| test_store_multi_case_requires_selection / test_events_pagination_and_private_config / test_duplicate_commands_and_no_queue / test_http_loopback_readonly_control_boundary | V2 fixtures；原并发、隐私、分页、HTTP 边界断言保留 |
| test_recordings.py 全部 6 个测试 | 原历史校准路径和固定锚点 → V2 stage2_qa 与 regime；原文、缺失、只读、分数冲突、未知文件、符号链接、凭据白名单保留 |
| test_review:test_batch_identity_counts_and_mutable_report | 旧共享版本多批回退为 OLD_ONLY；移植为 V2 指纹版本隔离，保留调用计数、原文、来源与白名单 |
| test_incremental_call_and_symlink | V2 stage2_qa 路径；增量、负索引与符号链接断言保留 |
| test_stream_prefix_and_failed_generation | 旧 generation/act/rejections 表示 → V2 public_stream、generation_calls、render_audit；未来隔离、前缀、唯一调用绑定及歧义拒绝、驳回原因、失败验真保留 |
| test_exam_project_isolation_and_history_sources | Stage 5 result + Stage 4 seq/sources；保留版本/阶段隔离、来源标签、未来隔离，新增 regime/attribution/condition 字段 |
| test_batch_picker_distinguishes_qa_pass_from_newer_preflight | OLD_ONLY 批次 stage1 文件 → V2 Stage 2 QA 与 Stage 3 preflight 不混淆 |
| test_write_trace_records_disk_and_sync_outcome / test_captured_multi_file_multi_edit | 原实采写入哈希、多文件多次修改与同步失败全部保留 |
| test_scan_index.py 全部测试 | V2 目录夹具和 Stage 4 public_stream；所有调度、并发、空闲不读正文、多标签、半写恢复、追加替换断言保留 |
| 新增 test_v2_nested_qa_item_and_condition_whitelist | 真实 V2 report.case + records.item 的来源字段展平，不猜 expected/parsed，保留凭据白名单 |
| 新增 test_missing_write_capture_never_reconstructs | 缺实采写入明确证据不足，旧底座重建不再使用 |

| 新增 test_v2_coding_raw_turns_are_available | 实际 Stage 3 records/log 与 Stage 5 coding_natural 条件可打开原始工具轮次和回显 |

# Deleted dataset tests

These test functions assert the retired refund business APIs and fixed hand-written examples. They are outside the requested harness/tests + visualization/tests pytest denominator. All are OLD_ONLY; generated V2 judge/reference/wrong-path invariants remain in test_v2_coding.py and test_compiler.py.

| Removed test | Classification |
|---|---|
| `datasets/refund_four/materials/amount/tests/test_case.py::test_recovery_amount` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/materials/appeal/tests/test_case.py::test_appeal` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/materials/release/tests/test_case.py::test_release` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/materials/reporting/tests/test_case.py::test_report_requests` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/repo_base/tests_base/test_public.py::test_amount_interface` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/repo_base/tests_base/test_public.py::test_reporting_interface` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_four/repo_base/tests_base/test_review_interfaces.py::test_public_review_interfaces` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_project/materials/amount/tests/test_case.py::test_recovery_amount` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_project/materials/reporting/tests/test_case.py::test_report_requests` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_project/repo_base/tests_base/test_public.py::test_amount_interface` | OLD_ONLY: retired business API / fixed hand-written example |
| `datasets/refund_project/repo_base/tests_base/test_public.py::test_reporting_interface` | OLD_ONLY: retired business API / fixed hand-written example |
