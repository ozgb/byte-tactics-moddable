(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "f") (param i32) (result i32)
    (memory.fill (local.get 0) (i32.const 0) (i32.const 0))
    (i32.const 7))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))
