# frozen_string_literal: true

module Features
  module Demo
    class App < Roda
      route do |r|
        r.root { "demo" }
      end
    end
  end
end
