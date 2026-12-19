(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "add32") (result i32)
    f32.const 1
    f32.const 2
    f32.add))
