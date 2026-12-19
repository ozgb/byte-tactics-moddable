(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "lanes") (result i32)
    (i32x4.extract_lane 0 (i32x4.add (v128.const i32x4 1 2 3 4) (v128.const i32x4 5 6 7 8))))
  (func (export "vector") (result i32)
    (i32.reinterpret_f32 (f32x4.extract_lane 0 (f32x4.add (v128.const f32x4 1 2 3 4) (v128.const f32x4 5 6 7 8))))))
