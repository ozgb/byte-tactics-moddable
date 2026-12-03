(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (import "display" "FrameBegin" (func $FrameBegin (param i32 i32 i32)))
  (import "display" "FrameEnd" (func $FrameEnd ))
  (import "display" "TargetCreate" (func $TargetCreate (param i32 i32 i32)))
  (data (i32.const 688160) "t\00")
  (func (export "Load") (param i32) (result i32) (i32.const 0))
  (func (export "Shutdown"))
  (func $draws_the_battle_view_of_one_frame_step_0
    (call $draws_the_battle_view_of_one_frame_step_1))
  (func $draws_the_battle_view_of_one_frame_step_1
    (call $draws_the_battle_view_of_one_frame_step_2))
  (func $draws_the_battle_view_of_one_frame_step_2
    (call $draws_the_battle_view_of_one_frame_step_3))
  (func $draws_the_battle_view_of_one_frame_step_3
    (call $draws_the_battle_view_of_one_frame_step_4))
  (func $draws_the_battle_view_of_one_frame_step_4
    (call $draws_the_battle_view_of_one_frame_step_5))
  (func $draws_the_battle_view_of_one_frame_step_5
    (call $draws_the_battle_view_of_one_frame_step_6))
  (func $draws_the_battle_view_of_one_frame_step_6
    (call $draws_the_battle_view_of_one_frame_step_7))
  (func $draws_the_battle_view_of_one_frame_step_7
    (call $TargetCreate (i32.const 688160) (i32.const 65536) (i32.const 65536)))
  (func (export "Frame") (param $in i32) (result i32)
    (call $FrameBegin (i32.load (local.get $in)) (i32.load offset=4 (local.get $in)) (i32.load offset=8 (local.get $in)))
    (call $draws_the_battle_view_of_one_frame_step_0)
    (call $FrameEnd)
    (i32.const 0)))
