from app.services.parsing.static_rules import run_basic_rules


AHB_SOURCE = """
module ahb_to_shake256_loader (
    input  wire        hclk,
    input  wire        hresetn,
    input  wire        hsel,
    input  wire [31:0] haddr,
    input  wire [1:0]  htrans,
    input  wire        hwrite,
    input  wire        hready,
    input  wire [31:0] hwdata,
    output reg         hreadyout,
    output wire [1:0]  hresp,
    output reg  [31:0] shake_data_out,
    output reg         shake_valid,
    input  wire        shake_ready
);
    localparam IDLE  = 2'b00;
    localparam WAIT  = 2'b01;
    reg [1:0] current_state, next_state;
    assign hresp = 2'b00;
    always @(posedge hclk or negedge hresetn) begin
        if (!hresetn) current_state <= IDLE;
        else current_state <= next_state;
    end
    always @(*) begin
        next_state = current_state;
        hreadyout  = 1'b1;
        case (current_state)
            IDLE: begin
                shake_valid = 1'b0;
                if (hsel && hwrite && htrans[1] && hready) begin
                    shake_data_out = hwdata;
                    shake_valid = 1'b1;
                    if (shake_ready) next_state = IDLE;
                    else begin
                        next_state = WAIT;
                        hreadyout  = 1'b0;
                    end
                end
            end
            WAIT: begin
                hreadyout = 1'b0;
                if (shake_ready) begin
                    next_state = IDLE;
                    hreadyout  = 1'b1;
                end
            end
        endcase
    end
endmodule
"""


def test_ahb_source_reports_risk_findings():
    findings = run_basic_rules(AHB_SOURCE)
    ids = {f.id for f in findings}
    assert "static-case-default" in ids
    assert "static-incomplete-comb-shake_data_out" in ids
    assert "static-incomplete-comb-shake_valid" in ids
    assert "static-handshake-comb-intent" in ids
    assert not any(i.startswith("static-blocking-seq-") for i in ids)


def test_sequential_blocking_assignment_is_detected():
    source = """
module bad_seq(input wire clk, input wire rst_n, output reg y);
always @(posedge clk or negedge rst_n) begin
  if (!rst_n) y = 1'b0;
  else y = 1'b1;
end
endmodule
"""
    findings = run_basic_rules(source)
    assert any(f.id.startswith("static-blocking-seq-") for f in findings)
