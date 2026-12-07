function love.conf(t)
  if os.getenv('CALMCARDS_DEMO_URL') then
    t.identity = 'calmcards-demo'
  else
    t.identity = 'calmcards'
  end
  t.version = '11.4'
  t.window.title = 'CalmCards'
  t.window.width = 640
  t.window.height = 480
  t.window.resizable = true
  t.modules.physics = false
  t.modules.audio = false
  t.modules.sound = false
  t.modules.video = false
end
