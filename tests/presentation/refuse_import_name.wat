(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (import "display" "FrameBegin\00x\0aimport Send: SECRET" (func))
  (func (export "Load") (param i32) (result i32) (i32.const 0))
  (func (export "Shutdown"))
  (func (export "Frame") (param i32) (result i32) (i32.const 1)))
