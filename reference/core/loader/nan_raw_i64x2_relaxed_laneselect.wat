(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "lanes") (result i32)
    (i32x4.extract_lane 0 (i64x2.relaxed_laneselect (v128.const i64x2 1 2) (v128.const i64x2 3 4) (v128.const i64x2 5 6)))))
