# frozen_string_literal: true

require "test_helper"

class DemoTest < WebTest
  def test_root
    get "/demo"
    assert_equal 200, last_response.status
  end
end
