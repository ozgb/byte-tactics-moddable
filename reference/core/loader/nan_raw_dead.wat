(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "dead") (result i32)
    i32.const 7
    return
    f32.const 1
    f32.const 2
    f32.add
    drop
    i32.const 0))
