(module
  (memory 1 1 shared)
  (func (export "f") (param i32) (result i32)
    (i32.atomic.load (local.get 0)))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))
