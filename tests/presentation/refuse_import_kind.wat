(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (import "display" "FrameEnd" (global i32))
  (func (export "Load") (param i32) (result i32) (i32.const 0))
  (func (export "Shutdown"))
  (func (export "Frame") (param i32) (result i32) (i32.const 1)))
