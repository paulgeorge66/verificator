module sub_logic (
    input clk,
    input rst_n,
    output reg q
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) q <= 1'b0;
        else q <= 1'b1;
    end
endmodule

module system_top (
    input clk,
    input rst, // Active high reset
    output out
);
    // Bug: 'sub_logic' expects active-low rst_n, but 'rst' is active-high
    sub_logic i_sub (.clk(clk), .rst_n(rst), .q(out));
endmodule
