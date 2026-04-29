module axi_aw_bridge (
    input  wire       ACLK,
    input  wire       ARESETn,
    input  wire       awready,
    output reg        awvalid,
    output reg [7:0]  awaddr
);
    always @(posedge ACLK or negedge ARESETn) begin
        if (!ARESETn) begin
            awvalid <= 1'b0;
            awaddr  <= 8'h00;
        end else if (awready) begin
            awvalid <= 1'b0;
            awaddr  <= awaddr + 8'h04;
        end else begin
            awvalid <= 1'b1;
            awaddr  <= awaddr + 8'h04;
        end
    end
endmodule
